"""Independent pure-tool contract tests using a mini timetable, not holdout answers.

No model or network calls. This suite exercises the calendar semantics on data
different from the benchmark and protects against regression in the baseline.
"""
from copy import deepcopy
import unittest
from aftermidnight import lookup_departures, _validate_query, _finalize_model_answer, AgentError

def trip(t,s,departure,arrival,w="yes"):
    return {"trip_id":t,"service_id":s,"origin":"Campus Library","destination":"Dorm Village",
            "departure":departure,"arrival":arrival,"wheelchair":w}

def schedule():
    return {
        "synthetic":True,"timezone":"Asia/Kolkata",
        "stops":["Campus Library","Dorm Village"],
        "services":[
            {"service_id":"MON","weekdays":[0],"start_date":"2026-10-12","end_date":"2026-10-13"},
            {"service_id":"TUE","weekdays":[1],"start_date":"2026-10-12","end_date":"2026-10-13"},
            {"service_id":"SPECIAL","weekdays":[],"start_date":"2026-10-12","end_date":"2026-10-13"},
            {"service_id":"REMOVED","weekdays":[1],"start_date":"2026-10-12","end_date":"2026-10-13"}
        ],
        "exceptions":[{"service_id":"SPECIAL","date":"2026-10-13","type":"add"},
                      {"service_id":"REMOVED","date":"2026-10-13","type":"remove"}],
        "trips":[trip("MON_CANCELLED","MON","24:15","24:35"),
                 trip("MON_OVERNIGHT","MON","25:12","25:32"),
                 trip("MON_UNKNOWN","MON","25:05","25:25","unknown"),
                 trip("TUE_LATER","TUE","01:30","01:50"),
                 trip("TUE_EARLY","TUE","00:50","01:10","no"),
                 trip("TUE_SPECIAL","SPECIAL","02:00","02:20"),
                 trip("TUE_GHOST","REMOVED","00:02","00:22")],
        "cancellations":[{"trip_id":"MON_CANCELLED","service_date":"2026-10-12"}]
    }

def q(date="2026-10-13",time="01:00",wait=40,wheelchair=True,mode="earliest"):
    return {"date":date,"time":time,"origin":"Campus Library","destination":"Dorm Village",
            "wheelchair_required":wheelchair,"mode":mode,"max_wait_minutes":wait}

class LookupContractTests(unittest.TestCase):
    def test_fix_expands_prior_service_date(self):
        data=schedule()
        b=lookup_departures(q(),"baseline",data=data)
        f=lookup_departures(q(),"improved",data=data)
        self.assertEqual(b["candidates"][0]["trip_id"],"TUE_LATER")
        self.assertEqual(f["candidates"][0]["trip_id"],"MON_OVERNIGHT")
        self.assertEqual(f["candidates"][0]["departure"],"2026-10-13T01:12")
        self.assertEqual(f["candidates"][0]["service_date"],"2026-10-12")
        self.assertEqual(f["candidates"][0]["service_departure"],"25:12")

    def test_late_query_includes_next_calendar_service(self):
        data=schedule()
        r=lookup_departures(q(date="2026-10-12",time="23:58",wait=56,wheelchair=False),"improved",data=data)
        self.assertEqual([x["trip_id"] for x in r["candidates"]],["TUE_EARLY"])

    def test_cancelled_previous_service_day(self):
        data=schedule()
        r=lookup_departures(q(time="00:00",wait=30,wheelchair=False),"improved",data=data)
        self.assertEqual(r["candidates"],[])
        self.assertGreater(r["filter_counts"]["cancelled"],0)
        data["cancellations"]=[]
        r=lookup_departures(q(time="00:00",wait=30,wheelchair=False),"improved",data=data)
        self.assertEqual(r["candidates"][0]["trip_id"],"MON_CANCELLED")

    def test_calendar_exception_add_and_remove(self):
        r=lookup_departures(q(time="01:55",wait=10),"improved",data=schedule())
        self.assertEqual([x["trip_id"] for x in r["candidates"]],["TUE_SPECIAL"])
        r=lookup_departures(q(time="00:00",wait=10,wheelchair=False),"improved",data=schedule())
        self.assertEqual(r["candidates"],[])

    def test_unknown_accessibility_does_not_assert_safe(self):
        r=lookup_departures(q(time="01:00",wait=8),"improved",data=schedule())
        self.assertEqual(r["candidates"],[])
        self.assertEqual(r["unknown_accessibility_count"],1)
        status,selected,note=_finalize_model_answer({"status":"unknown_accessibility","trip_id":None},r,q(time="01:00",wait=8))
        self.assertEqual(status,"unknown_accessibility");self.assertIsNone(selected)

    def test_confirmed_accessibility_and_inclusive_end(self):
        r=lookup_departures(q(time="01:00",wait=12),"improved",data=schedule())
        self.assertEqual([x["trip_id"] for x in r["candidates"]],["MON_OVERNIGHT"])
        self.assertEqual(r["unknown_accessibility_count"],1)

    def test_tool_does_not_mutate_timetable(self):
        data=schedule();before=deepcopy(data)
        lookup_departures(q(),"improved",data=data)
        self.assertEqual(data,before)

    def test_model_cannot_invent_service(self):
        r=lookup_departures(q(),"improved",data=schedule())
        with self.assertRaises(AgentError):
            _finalize_model_answer({"status":"found","trip_id":"DOES_NOT_EXIST"},r,q())
        with self.assertRaises(AgentError):
            _finalize_model_answer({"status":"no_service","trip_id":None},r,q())

    def test_malformed_model_plan_rejected(self):
        with self.assertRaises(AgentError): _validate_query([])
        with self.assertRaises(AgentError): _validate_query({"action":"fake"})
        self.assertIsNone(_validate_query({"action":"lookup_departures",**q(time="25:00")}))
        self.assertIsNone(_validate_query({"action":"lookup_departures",**q(wait=-1)}))

if __name__=="__main__":
    unittest.main()
