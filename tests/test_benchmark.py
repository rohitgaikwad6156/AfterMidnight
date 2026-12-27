"""Offline unit tests: no model calls, no Sentry initialization."""
import unittest
from copy import deepcopy
from collections import Counter
from benchmark import check_frozen, paired_schedule, correctness, prepare_row, summarize
from benchmark_oracle import load_json, compile_event_index, oracle_query, verify_manifest, FixtureError

class FrozenOracleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture=load_json("timetable.json")
        cls.index=compile_event_index(cls.fixture)
        cls.cases={c["case_id"]:c for c in load_json("holdout.json")["cases"]}

    def result(self, case_id):
        return oracle_query(self.index,self.cases[case_id]["query"])

    def test_frozen_fixture_and_labels(self):
        self.assertEqual(len(check_frozen()),3)
        evidence=verify_manifest()
        self.assertEqual(evidence["holdout"],24)
        self.assertEqual(evidence["expanded_events"],52)

    def test_previous_service_day_and_exact_midnight(self):
        self.assertEqual(self.result("H01"),{"status":"found","trip_id":"HOL_LD_2418","departure":"2026-12-26T00:18"})
        self.assertEqual(self.result("H05")["departure"],"2026-12-26T00:00")
        self.assertEqual(self.result("H08")["departure"],"2026-12-27T00:05")
        self.assertEqual(self.result("H03")["trip_id"],"SAT_DL_2555")

    def test_cross_midnight_earliest_and_latest(self):
        self.assertEqual(self.result("H09")["trip_id"],"SUN_LD_0020")
        self.assertEqual(self.result("H10")["trip_id"],"SUN_NT_0010")
        self.assertEqual(self.result("H12")["departure"],"2026-12-28T00:15")

    def test_calendar_remove_and_add(self):
        self.assertEqual(self.result("H13")["status"],"no_service")
        self.assertEqual(self.result("H14")["trip_id"],"HOL_LD_1815")
        self.assertEqual(self.result("H15")["trip_id"],"EXTRA_NT_2335")
        self.assertFalse(any(t["service_date"]=="2026-12-25" and t["service_id"]=="WEEKDAY" for t in self.index))

    def test_cancellation_uses_service_date_not_civil_date(self):
        self.assertEqual(self.result("H16")["trip_id"],"SAT_LD_2427")
        self.assertFalse(any(t["trip_id"]=="SAT_LD_2412" for t in self.index))
        modified=deepcopy(self.fixture); modified["cancellations"]=[]
        self.assertEqual(oracle_query(compile_event_index(modified),self.cases["H16"]["query"])["trip_id"],"SAT_LD_2412")

    def test_accessibility_unknown_is_not_confirmed(self):
        self.assertEqual(self.result("H17"),{"status":"unknown_accessibility","trip_id":None,"departure":None})
        self.assertEqual(self.result("H18")["trip_id"],"SAT_LD_0050")
        self.assertEqual(self.result("H19")["status"],"unknown_accessibility")
        self.assertEqual(self.result("H20")["trip_id"],"SAT_TN_2510")
        q=deepcopy(self.cases["H17"]["query"])
        q.update(time="00:36",max_wait_minutes=4)
        self.assertEqual(oracle_query(self.index,q)["status"],"no_service")

    def test_invalid_timetable(self):
        changed=deepcopy(self.fixture);changed["trips"][0]["departure"]="24:61"
        with self.assertRaises(FixtureError): compile_event_index(changed)
        changed=deepcopy(self.fixture);changed["trips"] += [changed["trips"][0]]
        with self.assertRaises(FixtureError): compile_event_index(changed)

    def test_gtfs_hour_47_rolls_to_next_day(self):
        changed=deepcopy(self.fixture)
        changed["trips"].append({"trip_id":"END47","service_id":"HOL","origin":"Town Station","destination":"Campus Library","departure":"47:50","arrival":"47:59","wheelchair":"yes"})
        q={"date":"2026-12-26","time":"23:50","origin":"Town Station","destination":"Campus Library","max_wait_minutes":0,"wheelchair_required":True,"mode":"earliest"}
        self.assertEqual(oracle_query(compile_event_index(changed),q)["trip_id"],"END47")

class RunnerMathTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases=load_json("holdout.json")["cases"]

    def test_randomized_paired_balance(self):
        plan=paired_schedule(self.cases,42,20261227)
        self.assertEqual(len(plan),48)
        self.assertEqual(plan,paired_schedule(self.cases,42,20261227))
        self.assertNotEqual(plan,paired_schedule(self.cases,42,20261228))
        cmap={c["case_id"]:c["stratum"] for c in self.cases}
        ab=Counter()
        for a,b in zip(plan[0::2],plan[1::2]):
            self.assertEqual(a["case_id"],b["case_id"])
            self.assertEqual({a["variant"],b["variant"]},{"baseline","fixed"})
            self.assertEqual(a["seed"],b["seed"])
            self.assertEqual(a["order"],b["order"])
            ab[(cmap[a["case_id"]],a["order"])]+=1
        self.assertEqual(set(ab.values()),{2})
        self.assertEqual(len(set(c["case_id"] for c in plan)),24)
        self.assertNotIn("P01",{c["case_id"] for c in plan})

    def test_exact_score_not_coerced(self):
        expected=self.cases[0]["expected"]
        self.assertTrue(correctness(expected,expected))
        self.assertFalse(correctness(expected,{}))
        self.assertFalse(correctness(expected,None))
        self.assertFalse(correctness(expected,{"status":"found","departure":"2026-12-26T00:18","trip_id":"incorrect"}))
        self.assertFalse(correctness(expected,{**expected,"departure":"2026-12-26 00:18"}))
        self.assertFalse(correctness({"status":"no_service","trip_id":None,"departure":None},{"status":"no_service"}))

    def test_malformed_response_counts_as_failure(self):
        c=self.cases[0];step={"case_id":c["case_id"],"variant":"baseline","seed":42,"order":"AB","run_order":1}
        for malformed in [None, [], {"status":"found"}, {"status":"unknown","trip_id":None,"departure":None}]:
            row=prepare_row(c,step,malformed,25,"synthetic")
            self.assertTrue(row["runtime_error"]);self.assertFalse(row["correct"]);self.assertIsNone(row["total_tokens"])
        row=prepare_row(c,step,{**c["expected"],"input_tokens":False,"output_tokens":12},10,"synthetic")
        self.assertIsNone(row["total_tokens"])

    def test_pair_math_with_runtime_failure_retained(self):
        c=self.cases[0]
        a={"case_id":c["case_id"],"variant":"baseline","seed":42,"order":"AB","run_order":1}
        b={**a,"variant":"fixed","run_order":2}
        rows=[prepare_row(c,a,None,31,"synthetic",uncaught_type="TimeoutError"),
              prepare_row(c,b,{**c["expected"],"input_tokens":100,"output_tokens":30,"model_calls":2,"tool_calls":1},25,"synthetic")]
        summary=summarize(rows)
        self.assertEqual(summary["baseline"]["runs"],1)
        self.assertEqual(summary["baseline"]["error_runs"],1)
        self.assertIsNone(summary["baseline"]["total_tokens"])
        self.assertEqual(summary["fixed"]["total_tokens"],130)
        self.assertEqual(summary["fixed"]["correct"],1)
        self.assertEqual(summary["paired"]["fixed_only_correct"],1)
        self.assertEqual(summary["paired"]["pairs_with_token_counts"],0)

if __name__ == "__main__":
    unittest.main()
