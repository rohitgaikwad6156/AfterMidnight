"""Unit exercises only: these mocked model calls are NOT benchmark evidence."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import aftermidnight as a

QUERY = {
    "origin": "Town Station", "destination": "North Gate", "date": "2026-12-26",
    "time": "00:08", "wheelchair_required": False, "mode": "earliest", "max_wait_minutes": 90,
}


class CoreTests(unittest.TestCase):
    def test_gtfs_service_time_rollover(self):
        self.assertEqual(a._parse_service_time("24:12").total_seconds(), 24*3600+12*60)
        for value in ["24:60", "-1:00", "48:00", "broken"]:
            with self.assertRaises(ValueError, msg=value):
                a._parse_service_time(value)

    def test_plan(self):
        self.assertEqual(a._validate_query({"action": a.TOOL, **QUERY}), QUERY)
        self.assertIsNone(a._validate_query({"action": "clarify"}))
        self.assertIsNone(a._validate_query({"action": a.TOOL, **QUERY, "time": "24:12"}))
        self.assertIsNone(a._validate_query({"action": a.TOOL, **QUERY, "date": "2026-02-31"}))
        self.assertIsNone(a._validate_query({"action": a.TOOL, **QUERY, "origin": "not a stop"}))
        self.assertIsNone(a._validate_query({"action": a.TOOL, **QUERY, "max_wait_minutes": 1441}))
        with self.assertRaises(a.AgentError):
            a._validate_query({"action": "shell_command"})
        with self.assertRaises(a.AgentError):
            a._validate_query({"action": a.TOOL, **QUERY, "wheelchair_required": "false"})

    def test_baseline_observed_pilot_omission(self):
        result = a.lookup_departures(QUERY, "baseline")
        self.assertEqual(result["searched_service_dates"], ["2026-12-26"])
        self.assertEqual([x["trip_id"] for x in result["candidates"]], ["SAT_TN_0100"])

    def test_improved_pilot_recovers_prior_service_day(self):
        result = a.lookup_departures(QUERY, "improved")
        self.assertEqual(result["searched_service_dates"], ["2026-12-25","2026-12-26"])
        self.assertEqual(result["candidates"][0]["trip_id"], "HOL_TN_2412")
        self.assertEqual(result["candidates"][0]["departure"], "2026-12-26T00:12")
        self.assertEqual(result["candidates"][0]["service_date"], "2026-12-25")
        self.assertEqual(result["candidates"][0]["service_departure"], "24:12")

    def test_grounding_rejects_nonexistent_id(self):
        evidence = a.lookup_departures(QUERY, "baseline")
        with self.assertRaises(a.AgentError):
            a._finalize_model_answer({"status":"found", "trip_id":"fabricated"}, evidence, QUERY)
        with self.assertRaises(a.AgentError):
            a._finalize_model_answer({"status":"no_service", "trip_id":None}, evidence, QUERY)

    def test_grounded_answer_and_abstention(self):
        evidence = a.lookup_departures(QUERY, "baseline")
        status, selected, explanation = a._finalize_model_answer({"status":"found","trip_id":"SAT_TN_0100"}, evidence, QUERY)
        self.assertEqual(status, "found")
        self.assertEqual(selected["departure"], "2026-12-26T01:00")
        self.assertIn("service date", explanation)
        status, selected, _ = a._finalize_model_answer(
            {"status":"unknown_accessibility","trip_id":None},
            {"candidates":[], "unknown_accessibility_count":1}, QUERY)
        self.assertEqual((status,selected), ("unknown_accessibility",None))
        with self.assertRaises(a.AgentError):
            a._finalize_model_answer({"status":"no_service","trip_id":None},
                                     {"candidates":[], "unknown_accessibility_count":1}, QUERY)

    def test_mocked_model_is_not_a_benchmark(self):
        def mocked_chat(ctx, messages, schema, stage):
            ctx["model_steps"].append({"stage": stage, "prompt_eval_count": 10,
                "eval_count": 5, "response_model": "mock-unit-only"})
            return {"action": a.TOOL, **QUERY} if stage=="plan" else {
                "status":"found", "trip_id":"SAT_TN_0100"}
        with patch("aftermidnight._init_tracing", return_value=False), \
             patch("aftermidnight._model_chat", side_effect=mocked_chat):
            result = a.run_agent("Unit test only", "baseline")
        self.assertEqual(result["status"], "found")
        self.assertEqual(result["trip_id"], "SAT_TN_0100")
        self.assertEqual(result["model_calls"], 2)
        self.assertEqual(result["tool_calls"], 1)
        self.assertEqual(result["input_tokens"], 20)
        self.assertIsNone(result["trace_id"])


if __name__ == "__main__":
    unittest.main()
