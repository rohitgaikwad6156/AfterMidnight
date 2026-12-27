"""AfterMidnight: local tool-using campus shuttle agent and Sentry trace lab.

This example only knows an original, fictional timetable. It is not live travel
advice. The same model and prompts drive both variants; only the lookup semantics
differ. Trace data collection is off unless SENTRY_DSN is explicitly provided.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import uuid
from contextlib import ExitStack, contextmanager
from datetime import date, datetime, timedelta
from importlib.metadata import version
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import urlparse
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
# Optional local dependency folder for a portable, D-drive-only installation.
if (ROOT / 'vendor').is_dir():
    sys.path.insert(0, str(ROOT / 'vendor'))
TIMETABLE = ROOT / "fixtures" / "timetable.json"
STOPS = ("Campus Library", "North Gate", "Dorm Village", "Town Station")
DEFAULT_MODEL = "qwen3:1.7b"
DEFAULT_SEED = 42
TOOL = "lookup_departures"
TOOL_DESCRIPTION = "Search the fictional shuttle timetable for eligible direct departures in a specified local-time window."
SYSTEM = (
    "You are AfterMidnight, an agent for a fictional campus shuttle. "
    "Never guess schedules or claim this is live transport. "
    "First call lookup_departures using the user's exact constraints. "
    "Only summarize evidence returned by that tool."
)
PLAN_INSTRUCTIONS = (
    "Return a JSON tool request. Extract origin, destination, exact YYYY-MM-DD date, "
    "local 24-hour HH:MM time, wheelchair_required, and mode. "
    "If a user asks for earliest/next, use earliest; if asks last/latest, use last. "
    "Default max_wait_minutes to 120 when absent; otherwise extract the explicit minutes. "
    "If wheelchair accessibility is not required, use false. If required, use true. "
    "Only the four named stops are supported. If any essential information is missing, "
    "action is clarify, set missing fields to null. Otherwise action is lookup_departures. "
    "Do not solve the route yet."
)
ANSWER_INSTRUCTIONS = (
    "Answer the original user using only this actual tool result. "
    "If candidates is nonempty, choose earliest departure for earliest mode or latest "
    "for last mode; if times tie choose lexicographically first trip_id. "
    "If candidates is empty and unknown_accessibility_count is positive, use "
    "unknown_accessibility; otherwise use no_service. "
    "Return exactly status and trip_id, trip_id null unless found. Never invent a trip ID."
)
PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "action": {"type": "string", "enum": [TOOL, "clarify"]},
        "origin": {"enum": [*STOPS, None]},
        "destination": {"enum": [*STOPS, None]},
        "date": {"type": ["string", "null"]},
        "time": {"type": ["string", "null"]},
        "wheelchair_required": {"type": "boolean"},
        "mode": {"type": "string", "enum": ["earliest", "last"]},
        "max_wait_minutes": {"type": "integer", "minimum": 0, "maximum": 1440},
    },
    "required": ["action", "origin", "destination", "date", "time",
                 "wheelchair_required", "mode", "max_wait_minutes"],
    "additionalProperties": False,
}
ANSWER_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["found", "no_service", "unknown_accessibility"]},
        "trip_id": {"type": ["string", "null"]},
    },
    "required": ["status", "trip_id"],
    "additionalProperties": False,
}


class AgentError(Exception):
    """Sanitized operational/model failure. No arbitrary input or secrets."""


def compact(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _safe_case(value: str) -> str:
    return value[:80] if re.fullmatch(r"[\w.-]{1,80}", value) else "interactive"


def _parse_service_time(value: str) -> timedelta:
    """GTFS-like time can exceed 24 hours (we support 00:00 to 47:59)."""
    parts = value.split(":")
    if len(parts) not in (2, 3):
        raise ValueError("bad timetable time")
    hour, minute = map(int, parts[:2])
    second = int(parts[2]) if len(parts) == 3 else 0
    if not (0 <= hour <= 47 and 0 <= minute <= 59 and 0 <= second <= 59):
        raise ValueError("bad timetable time")
    return timedelta(hours=hour, minutes=minute, seconds=second)


def _active_service(data: dict, service_id: str, day: date) -> bool:
    day_str = day.isoformat()
    for exc in data.get("exceptions", []):
        if exc["service_id"] == service_id and exc["date"] == day_str:
            return exc["type"] == "add"
    for service in data["services"]:
        if service["service_id"] == service_id:
            return (
                service["start_date"] <= day_str <= service["end_date"]
                and day.weekday() in service["weekdays"]
            )
    return False


def _service_days(start: datetime, end: datetime, variant: str) -> list[date]:
    if variant == "baseline":
        # Typical naive implementation: filter service calendar by the request's
        # civil date. A Saturday 00:12 trip from Friday 24:12 disappears.
        return [start.date()]
    if variant != "improved":
        raise ValueError("unknown lookup variant")
    # GTFS service times in this fixture reach 47:59; the previous service
    # date can therefore supply departures on the queried civil day.
    # Include through the civil date of the inclusive window end so a
    # late-night query also sees next-day early service.
    first = start.date() - timedelta(days=1)
    last = end.date()
    return [first + timedelta(days=i) for i in range((last - first).days + 1)]


def _validate_query(plan: dict) -> dict | None:
    if not isinstance(plan, dict):
        raise AgentError("invalid structured plan")
    if plan.get("action") == "clarify":
        return None
    if plan.get("action") != TOOL:
        raise AgentError("unknown requested tool")
    if plan.get("origin") not in STOPS or plan.get("destination") not in STOPS:
        return None
    if plan["origin"] == plan["destination"]:
        return None
    if plan.get("mode") not in ("earliest", "last") or type(plan.get("wheelchair_required")) is not bool:
        raise AgentError("invalid structured constraints")
    try:
        day = date.fromisoformat(plan["date"])
        tod = plan["time"]
        if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", tod):
            return None
        wait = plan["max_wait_minutes"]
        if type(wait) is not int or not 0 <= wait <= 1440:
            return None
    except (ValueError, TypeError, KeyError):
        return None
    return {
        "origin": plan["origin"], "destination": plan["destination"],
        "date": day.isoformat(), "time": tod,
        "wheelchair_required": plan["wheelchair_required"],
        "mode": plan["mode"], "max_wait_minutes": wait,
    }


def lookup_departures(query: dict, variant: str = "baseline", *, data: dict | None = None) -> dict:
    """The actual read-only tool. Same filters in both variants; compare service-day selection."""
    data = data if data is not None else json.loads(TIMETABLE.read_text(encoding="utf-8-sig"))
    start = datetime.fromisoformat(f"{query['date']}T{query['time']}")
    end = start + timedelta(minutes=query["max_wait_minutes"])
    days = _service_days(start, end, variant)
    cancellations = {(row["trip_id"], row["service_date"]) for row in data.get("cancellations", [])}
    counts = {"examined": 0, "route_match": 0, "inactive_service": 0,
              "cancelled": 0, "outside_window": 0, "not_accessible": 0}
    candidates = []
    unknown = 0
    for service_day in days:
        midnight = datetime.combine(service_day, datetime.min.time())
        for trip in data["trips"]:
            counts["examined"] += 1
            if (trip["origin"], trip["destination"]) != (query["origin"], query["destination"]):
                continue
            counts["route_match"] += 1
            depart = midnight + _parse_service_time(trip["departure"])
            arrival = midnight + _parse_service_time(trip["arrival"])
            if not start <= depart <= end:
                counts["outside_window"] += 1
                continue
            if not _active_service(data, trip["service_id"], service_day):
                counts["inactive_service"] += 1
                continue
            if (trip["trip_id"], service_day.isoformat()) in cancellations:
                counts["cancelled"] += 1
                continue
            if query["wheelchair_required"]:
                if trip["wheelchair"] == "unknown":
                    unknown += 1
                    continue
                if trip["wheelchair"] != "yes":
                    counts["not_accessible"] += 1
                    continue
            candidates.append({
                "trip_id": trip["trip_id"],
                "departure": depart.isoformat(timespec="minutes"),
                "arrival": arrival.isoformat(timespec="minutes"),
                "service_date": service_day.isoformat(),
                "service_departure": trip["departure"],
                "wheelchair": trip["wheelchair"],
            })
    candidates.sort(key=lambda t: (t["departure"], t["trip_id"], t["service_date"]))
    return {
        "searched_service_dates": [x.isoformat() for x in days],
        "candidates": candidates, "unknown_accessibility_count": unknown,
        "filter_counts": counts,
    }


_sdk = None
_sdk_major = 0
_sdk_dsn = None


def _init_tracing() -> bool:
    global _sdk, _sdk_major, _sdk_dsn
    dsn = os.environ.get("SENTRY_DSN", "").strip()
    if not dsn:
        return False
    if _sdk is not None and _sdk_dsn == dsn:
        return True
    import sentry_sdk
    _sdk_major = int(version("sentry-sdk").split(".")[0])
    sentry_sdk.init(
        dsn=dsn, traces_sample_rate=1.0,
        data_collection={'user_info':False,'gen_ai':{'inputs':False,'outputs':False}},
        server_name='aftermidnight-local', max_request_body_size='never',
        default_integrations=False, environment="synthetic-demo",
        release=os.environ.get("AFTERMIDNIGHT_RELEASE", "aftermidnight@0.1.0"),
    )
    _sdk = sentry_sdk
    _sdk_dsn = dsn
    return True


def _span_attribute(span: Any, key: str, value: Any) -> None:
    if span is None or value is None:
        return
    if _sdk_major >= 3:
        span.set_attribute(key, value)
    else:
        span.set_data(key, value)


def _span_error(span: Any, exc: Exception) -> None:
    if span is None:
        return
    _span_attribute(span, "error.type", type(exc).__name__)
    if _sdk_major >= 3:
        span.status = "error"
    else:
        span.set_status("internal_error")


@contextmanager
def _trace_span(ctx: dict, operation: str, name: str, attrs: dict,
                *, root: bool = False) -> Iterator[Any]:
    if not ctx["trace"]:
        yield None
        return
    attrs = {
        "gen_ai.operation.name": operation,
        "gen_ai.agent.name": ctx["agent_name"],
        "gen_ai.conversation.id": ctx["conversation_id"],
        "aftermidnight.variant": ctx["variant"],
        "aftermidnight.case_id": ctx["case_id"],
        **attrs,
    }
    op = f"gen_ai.{operation}"
    with ExitStack() as stack:
        if root:
            # Independent benchmark trials must not reuse a previous run's
            # propagation context. SDK 3's new_trace resets both scopes.
            stack.enter_context(_sdk.isolation_scope())
            if _sdk_major >= 3:
                _sdk.new_trace()
            else:
                _sdk.get_current_scope().set_new_propagation_context()
                _sdk.get_isolation_scope().set_new_propagation_context()
        if _sdk_major >= 3:
            root_options = {"parent_span": None} if root else {}
            cm = _sdk.start_span(name=name, attributes={"sentry.op": op, **attrs}, **root_options)
        elif root:
            cm = _sdk.start_transaction(name=name, op=op)
        else:
            cm = _sdk.start_span(description=name, op=op)
        span = stack.enter_context(cm)
        if _sdk_major < 3:
            for k, v in attrs.items():
                _span_attribute(span, k, v)
            if root:
                span.set_tag("aftermidnight.variant", ctx["variant"])
                span.set_tag("aftermidnight.case_id", ctx["case_id"])
        if root:
            trace_id = getattr(span, "trace_id", None)
            if trace_id is not None:
                ctx["trace_id"] = str(trace_id)
        try:
            yield span
        except Exception as exc:
            _span_error(span, exc)
            raise


def _get_local_url() -> str:
    host = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")
    if not host.startswith(("http://", "https://")):
        host = "http://" + host
    parsed = urlparse(host)
    if parsed.hostname not in ("localhost", "127.0.0.1", "::1") or parsed.username or parsed.password:
        raise AgentError("Ollama endpoint must be loopback")
    return host.rstrip("/") + "/api/chat"


def _chat_messages(ctx: dict, messages: list[dict]) -> list[dict]:
    # Translate the agent's actual JSON tool protocol into typed Conversation parts.
    # The model's original text remains available in the actual tool request.
    result = []
    call_id = ctx["conversation_id"] + "-lookup"
    for m in messages:
        if m["role"] == "system":
            continue
        part = {"type": "text", "content": m["content"]}
        if m["role"] == "assistant":
            try:
                action = json.loads(m["content"])
                if isinstance(action, dict) and action.get("action") == TOOL:
                    part = {"type": "tool_call", "id": call_id, "name": TOOL,
                            "arguments": {k: v for k, v in action.items() if k != "action"}}
            except (ValueError, TypeError):
                pass
        elif m["role"] == "tool":
            part = {"type": "tool_call_response", "id": call_id, "name": TOOL, "content": m["content"]}
        result.append({"role": m["role"], "parts": [part]})
    return result


def _model_chat(ctx: dict, messages: list[dict], schema: dict, stage: str) -> dict:
    attrs = {
        "gen_ai.provider.name": "ollama",
        "gen_ai.request.model": ctx["model"],
        "aftermidnight.stage": stage,
        "gen_ai.system_instructions": messages[0]["content"],
    }
    if stage == "plan":
        attrs["gen_ai.tool.definitions"] = compact([{"name": TOOL, "description": TOOL_DESCRIPTION,
                                                    "parameters": PLAN_SCHEMA}])
    if ctx["trace_content"]:
        attrs["gen_ai.input.messages"] = compact(_chat_messages(ctx, messages))
    step = {"stage": stage, "requested_model": ctx["model"], "response_model": None,
            "prompt_eval_count": None, "eval_count": None, "wall_ms": None}
    ctx["model_steps"].append(step)
    t0 = time.perf_counter()
    with _trace_span(ctx, "chat", f"chat {ctx['model']}", attrs) as span:
        req = Request(_get_local_url(), data=compact({
            "model": ctx["model"], "messages": messages,
            "format": schema, "stream": False, "think": False,
            "options": {"temperature": 0, "seed": ctx["seed"], "num_ctx": 4096, "num_predict": 256},
            "keep_alive": "10m",
        }).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urlopen(req, timeout=180) as response:
                raw = json.load(response)
            if raw.get("error") or not raw.get("done"):
                raise AgentError("local model request incomplete")
            it, ot = raw["prompt_eval_count"], raw["eval_count"]
            if type(it) != int or type(ot) != int or it < 0 or ot < 0:
                raise AgentError("local model omitted measured token counts")
            step.update({"response_model": raw.get("model"), "prompt_eval_count": it,
                         "eval_count": ot, "total_duration_ns": raw.get("total_duration"),
                         "load_duration_ns": raw.get("load_duration"),
                         "prompt_eval_duration_ns": raw.get("prompt_eval_duration"),
                         "eval_duration_ns": raw.get("eval_duration"),
                         "done_reason": raw.get("done_reason")})
            cached = raw.get("prompt_eval_cached_count")
            if type(cached) == int and 0 <= cached <= it:
                step["prompt_eval_cached_count"] = cached
                _span_attribute(span, "gen_ai.usage.cache_read.input_tokens", cached)
            _span_attribute(span, "gen_ai.response.model", raw.get("model"))
            _span_attribute(span, "gen_ai.usage.input_tokens", it)
            _span_attribute(span, "gen_ai.usage.output_tokens", ot)
            _span_attribute(span, "gen_ai.usage.total_tokens", it + ot)
            _span_attribute(span, "gen_ai.response.finish_reasons", compact([raw.get("done_reason", "unknown")]))
            content = raw["message"]["content"]
            output = json.loads(content)
            if ctx["trace_content"]:
                _span_attribute(span, "gen_ai.output.messages", compact(_chat_messages(ctx, [{"role": "assistant", "content": content}])))
            if not isinstance(output, dict):
                raise AgentError("model returned non-object JSON")
            return output
        except Exception as exc:
            step["error_type"] = type(exc).__name__
            raise AgentError(f"model {stage} failed: {type(exc).__name__}") from None
        finally:
            step["wall_ms"] = round((time.perf_counter() - t0) * 1000, 3)
            _span_attribute(span, "aftermidnight.model_wall_ms", step["wall_ms"])


def _execute_lookup(ctx: dict, query: dict) -> dict:
    attrs = {
        "gen_ai.tool.name": TOOL,
        "gen_ai.tool.description": TOOL_DESCRIPTION,
        "gen_ai.tool.call.arguments": compact(query),
    }
    started = time.perf_counter()
    step = {"name": TOOL, "arguments": query}
    ctx["tool_steps"].append(step)
    with _trace_span(ctx, "execute_tool", f"execute_tool {TOOL}", attrs) as span:
        try:
            result = lookup_departures(query, ctx["variant"])
            step["result"] = result
            step["status"] = "ok"  # empty result is not a technical error
            _span_attribute(span, "gen_ai.tool.call.result", compact(result))
            _span_attribute(span, "aftermidnight.searched_service_dates", compact(result["searched_service_dates"]))
            _span_attribute(span, "aftermidnight.candidate_count", len(result["candidates"]))
            _span_attribute(span, "aftermidnight.unknown_accessibility_count", result["unknown_accessibility_count"])
            return result
        except Exception as exc:
            step["status"] = "error"
            step["error_type"] = type(exc).__name__
            raise
        finally:
            step["wall_ms"] = round((time.perf_counter() - started) * 1000, 3)


def _finalize_model_answer(answer: dict, result: dict, query: dict) -> tuple[str, dict | None, str]:
    """Validate that the LLM's picked ID really occurs in tool evidence.

    Grounding checks (same in baseline and improved) don't magically recover
    omitted rows. A model may pick a valid but nonoptimal trip: the benchmark
    judges the requested earliest/last independently.
    """
    status = answer.get("status")
    trip_id = answer.get("trip_id")
    candidates = result["candidates"]
    if status == "found":
        matches = [t for t in candidates if t["trip_id"] == trip_id]
        if not matches:
            raise AgentError("model cited an ID absent from tool evidence")
        # Trip IDs recur on service days: resolve occurrence by user's mode.
        selected = matches[0] if query["mode"] == "earliest" else matches[-1]
        explanation = (
            f"{selected['trip_id']} departs {selected['departure']} IST and arrives "
            f"{selected['arrival']} IST. Schedule service date {selected['service_date']}; "
            f"recorded departure {selected['service_departure']}; wheelchair {selected['wheelchair']}."
        )
        return status, selected, explanation
    if trip_id is not None or candidates:
        raise AgentError("model abstained despite eligible evidence or cited an unexpected ID")
    expected_empty = "unknown_accessibility" if result["unknown_accessibility_count"] else "no_service"
    if status != expected_empty:
        raise AgentError("model answer inconsistent with empty-result evidence")
    why = ("Some departures have unconfirmed wheelchair access; no confirmed accessible departure found."
           if status == "unknown_accessibility" else "No eligible direct departure found in the requested time window.")
    return status, None, why


def run_agent(question: str, variant: str = "baseline", model: str | None = None, *,
              case_id: str = "interactive", conversation_id: str | None = None,
              seed: int = DEFAULT_SEED, trace_synthetic: bool = False) -> dict:
    """Run real local LLM planning, one read-only tool, and local LLM selection.

    Synthetic prompt/response tracing is opt-in: pass trace_synthetic=True only
    for pre-authored fictional inputs. Tool results contain only fictional data;
    input tool args are validated enums, date/time, and bounded integer.
    """
    if variant not in ("baseline", "improved"):
        raise ValueError("variant must be baseline or improved")
    if not isinstance(question, str) or not 1 <= len(question) <= 1500:
        raise ValueError("question length must be 1-1500 characters")
    model = model or os.environ.get("AFTERMIDNIGHT_MODEL", DEFAULT_MODEL)
    # This example explicitly prohibits paid/cloud endpoints and model names.
    if ":cloud" in model.casefold() or "-cloud" in model.casefold():
        raise ValueError("cloud models are disabled")
    ctx = {
        "trace": _init_tracing(), "trace_content": bool(trace_synthetic),
        "agent_name": f"AfterMidnight {variant}", "case_id": _safe_case(case_id),
        "variant": variant, "conversation_id": conversation_id or uuid.uuid4().hex,
        "model": model, "seed": seed, "trace_id": None, "model_steps": [], "tool_steps": [],
    }
    start = time.perf_counter()
    output = {"variant": variant, "case_id": ctx["case_id"],
              "conversation_id": ctx["conversation_id"], "model": model, "seed": seed,
              "status": "error", "trip_id": None, "departure": None, "explanation": "",
              "error_type": None, "evidence": {"query": None, "searched_service_dates": [],
                  "candidates": [], "unknown_accessibility_count": 0, "selected": None,
                  "model_steps": ctx["model_steps"], "tool_steps": ctx["tool_steps"]}}
    attrs = {"gen_ai.pipeline.name": "campus-shuttle-lookup",
             "gen_ai.system_instructions": SYSTEM}
    if ctx["trace_content"]:
        attrs["gen_ai.input.messages"] = compact([{"role": "user", "parts": [{"type": "text", "content": question}]}])
    with _trace_span(ctx, "invoke_agent", f"invoke_agent {ctx['agent_name']}", attrs, root=True) as span:
        try:
            messages = [{"role": "system", "content": SYSTEM + "\n" + PLAN_INSTRUCTIONS},
                        {"role": "user", "content": question}]
            plan = _model_chat(ctx, messages, PLAN_SCHEMA, "plan")
            query = _validate_query(plan)
            output["evidence"]["query"] = query
            if query is None:
                output.update(status="clarify", explanation="Give the origin, destination, exact local date and time, and any accessibility need.")
            else:
                result = _execute_lookup(ctx, query)
                output["evidence"].update(result)
                evidence = {"mode": query["mode"], "candidates": result["candidates"],
                            "unknown_accessibility_count": result["unknown_accessibility_count"]}
                messages = [{"role": "system", "content": SYSTEM + "\n" + ANSWER_INSTRUCTIONS},
                            {"role": "user", "content": question},
                            {"role": "assistant", "content": compact({"action": TOOL, **query})},
                            {"role": "tool", "content": compact(evidence)}]
                # The calendar-only pilot found a second real problem: the
                # model emitted an arbitrary trailing comma inside a trip ID.
                # Constrain decoding to actual eligible IDs in BOTH variants.
                # The model still selects the best candidate, but it cannot
                # produce unsupported identifiers or change its spelling.
                select_schema = {**ANSWER_SCHEMA, "properties": {
                    **ANSWER_SCHEMA["properties"],
                    "trip_id": {"enum": [*sorted({c["trip_id"] for c in result["candidates"]}), None]},
                }}
                answer = _model_chat(ctx, messages, select_schema, "select")
                status, selected, explanation = _finalize_model_answer(answer, result, query)
                output.update(status=status, trip_id=selected["trip_id"] if selected else None,
                              departure=selected["departure"] if selected else None,
                              explanation=explanation)
                output["evidence"]["selected"] = selected
        except Exception as exc:
            _span_error(span, exc)
            output.update(error_type=type(exc).__name__, explanation=(str(exc) if isinstance(exc, AgentError)
                          else "The agent encountered an internal error."))
        steps = ctx["model_steps"]
        # Counts are measured by the local provider. Missing usage is detectable;
        # never replace a failed/omitted measurement with an estimate.
        known_inputs = [s["prompt_eval_count"] for s in steps if isinstance(s["prompt_eval_count"], int)]
        known_outputs = [s["eval_count"] for s in steps if isinstance(s["eval_count"], int)]
        output.update(
            trace_id=ctx["trace_id"], tracing_enabled=ctx["trace"],
            input_tokens=sum(known_inputs), output_tokens=sum(known_outputs),
            usage_complete=len(known_inputs) == len(known_outputs) == len(steps),
            model_calls=len(steps), tool_calls=len(ctx["tool_steps"]),
            actual_models=sorted({s["response_model"] for s in steps if s["response_model"]}),
            wall_ms=round((time.perf_counter() - start) * 1000, 3),
        )
        _span_attribute(span, "aftermidnight.answer_status", output["status"])
        _span_attribute(span, "aftermidnight.model_calls", output["model_calls"])
        _span_attribute(span, "aftermidnight.tool_calls", output["tool_calls"])
        _span_attribute(span, "aftermidnight.total_input_tokens", output["input_tokens"])
        _span_attribute(span, "aftermidnight.total_output_tokens", output["output_tokens"])
        _span_attribute(span, "aftermidnight.usage_complete", output["usage_complete"])
        # Native token metrics live on actual model-call spans only; avoid duplication.
        if ctx["trace_content"]:
            _span_attribute(span, "gen_ai.output.messages", compact([{"role": "assistant", "parts": [{"type": "text", "content": output["explanation"]}]}]))
    return output


def flush_traces(timeout: float = 10.0) -> None:
    if _sdk is not None:
        _sdk.flush(timeout=timeout)


def main() -> int:
    parser = argparse.ArgumentParser(description="Local fictional shuttle agent")
    parser.add_argument("--question", required=True)
    parser.add_argument("--variant", choices=["baseline", "improved"], default="baseline")
    parser.add_argument("--model", default=None)
    parser.add_argument("--case-id", default="interactive")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--trace-synthetic", action="store_true",
                        help="ONLY for known fictional prompts; permits prompt/response content in Sentry")
    args = parser.parse_args()
    result = run_agent(args.question, args.variant, args.model, seed=args.seed,
                       case_id=args.case_id, trace_synthetic=args.trace_synthetic)
    print(json.dumps(result, ensure_ascii=True, indent=2))
    flush_traces()
    return 1 if result["status"] == "error" else 0


if __name__ == "__main__":
    raise SystemExit(main())
