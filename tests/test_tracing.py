"""Offline Sentry serialization regression tests, NOT measured model runs."""
from __future__ import annotations
import json
from pathlib import Path
import sys
import unittest
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import aftermidnight as a

try:
    import sentry_sdk
    from sentry_sdk.transport import Transport
except ImportError:
    sentry_sdk = None


@unittest.skipUnless(sentry_sdk, "install pinned Sentry SDK for transport regression test")
class TracingTests(unittest.TestCase):
    def test_independent_traces_with_parented_children(self):
        class Memory(Transport):
            spans = []
            def capture_envelope(self, envelope):
                for item in envelope.items:
                    if item.type == "span":
                        self.spans.extend(json.loads(item.get_bytes()).get("items", []))

        # Dummy DSN routes exclusively to Memory (no network calls).
        old_sdk, old_major, old_dsn = a._sdk, a._sdk_major, a._sdk_dsn
        old_client = sentry_sdk.get_client()
        try:
            sentry_sdk.init(
                dsn="https://unused@invalid.example/1", transport=Memory,
                traces_sample_rate=1.0, default_integrations=False,
                data_collection={"user_info":False,"gen_ai":{"inputs":False,"outputs":False}},
            )
            a._sdk = sentry_sdk
            a._sdk_major = 3
            a._sdk_dsn = "unit-test-memory-only"
            contexts = []
            for variant in ("baseline", "improved"):
                ctx = dict(trace=True, agent_name=f"AfterMidnight {variant}",
                           conversation_id=uuid.uuid4().hex, variant=variant,
                           case_id="unit-test-only", trace_id=None)
                contexts.append(ctx)
                with a._trace_span(ctx, "invoke_agent", f"invoke_agent AfterMidnight {variant}", {}, root=True):
                    with a._trace_span(ctx, "chat", "chat unit-test-mock", {"gen_ai.request.model":"unit-test-mock"}) as span:
                        # Fabricated counters here test serialization only.
                        a._span_attribute(span, "gen_ai.usage.input_tokens", 12)
                        a._span_attribute(span, "gen_ai.usage.output_tokens", 3)
                    with a._trace_span(ctx, "execute_tool", "execute_tool lookup_departures", {"gen_ai.tool.name":"lookup_departures"}):
                        pass
            a.flush_traces()
            self.assertNotEqual(contexts[0]["trace_id"], contexts[1]["trace_id"])
            self.assertEqual(len(Memory.spans), 6)
            for ctx in contexts:
                spans = [s for s in Memory.spans if s["trace_id"] == ctx["trace_id"]]
                self.assertEqual(len(spans), 3)
                root = next(s for s in spans if s["name"].startswith("invoke_agent"))
                self.assertIsNone(root.get("parent_span_id"))
                self.assertTrue(all(s.get("parent_span_id")==root["span_id"] for s in spans if s is not root))
        finally:
            # Restore test process state. Never contact the previous client's endpoint.
            sentry_sdk.get_global_scope().set_client(old_client)
            a._sdk, a._sdk_major, a._sdk_dsn = old_sdk, old_major, old_dsn

    def test_typed_tool_message_correlation(self):
        ctx={"conversation_id":"unit-test"}
        msgs=a._chat_messages(ctx, [
            {"role":"assistant","content":json.dumps({"action":a.TOOL,"origin":"Town Station"})},
            {"role":"tool","content":"{}"},
        ])
        call, result = (m["parts"][0] for m in msgs)
        self.assertEqual(call["type"], "tool_call")
        self.assertEqual(result["type"], "tool_call_response")
        self.assertEqual(call["id"], result["id"])
        self.assertEqual(call["name"], a.TOOL)


if __name__ == "__main__":
    unittest.main()
