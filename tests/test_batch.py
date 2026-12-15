"""Offline tests for dataset validation, grading, job coordination, and batch API."""
import http.client
import json
import threading
import time
import unittest
from threading import BoundedSemaphore, Event
from unittest.mock import patch

from ticket_triage.batch import BatchJob, BatchStore, annotate_results, parse_csv, summarize, MAX_ROWS
from ticket_triage.dashboard import make_server, validate_batch_request, compare_models

HEADER = "id,ticket,expected_category,expected_priority\n"
CSV = HEADER + 'A,"Invoice, duplicate",billing,medium\nB,Where are your hours?,general,low\n'
MODELS = [{"id": "baseline", "label": "Offline baseline", "provider":"Local", "model": "keyword-baseline"}]


def wait_for(predicate, timeout=3):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return
        time.sleep(.01)
    raise AssertionError("Timed out awaiting batch state")


class ParseTests(unittest.TestCase):
    def test_valid_and_normalized(self):
        self.assertEqual(parse_csv("\ufeff" + CSV)[0]["ticket"], "Invoice, duplicate")
        row = parse_csv("ticket,expected_category,expected_priority\nhello, General ,LOW\n")[0]
        self.assertEqual((row["id"], row["expected_category"], row["expected_priority"]), ("T001","general","low"))

    def test_invalid(self):
        for bad in ("", "ticket,category\nhello,general\n", HEADER, HEADER+"x,ticket,unknown,low\n",
                    HEADER+"x,ticket,general,wrong\n", HEADER+"a,t,general,low\na,u,general,low\n",
                    HEADER+"a,,general,low\n", HEADER+"a,t,general\n", HEADER+"a,t,general,low,extra\n",
                    HEADER+'a,"unterminated,general,low\n', HEADER+"a,"+"x"*8001+",general,low\n",
                    HEADER+"\n".join(f"{i},ticket,general,low" for i in range(MAX_ROWS+1))):
            with self.subTest(bad=bad[:100]), self.assertRaises(ValueError):
                parse_csv(bad)

    def test_live_consent_required(self):
        with self.assertRaisesRegex(ValueError, "charges"):
            validate_batch_request({"csv":CSV, "models":["openai"], "confirm_live":False})
        with self.assertRaises(ValueError):
            validate_batch_request({"csv":CSV, "models":["baseline"], "confirm_live":"true"})

    def test_failed_runs_count_in_denominator(self):
        a,b=parse_csv(CSV)
        first=annotate_results(a,[{"id":"baseline","status":"ok","elapsed_ms":13,"result":{"category":"billing","priority":"low"}}])
        failure=annotate_results(b,[{"id":"baseline","status":"error","elapsed_ms":99,"error":"Provider unavailable"}])
        metric=summarize([first,failure],MODELS)[0]
        self.assertEqual((metric["attempted"],metric["valid"],metric["failed"]),(2,1,1))
        self.assertEqual((metric["category_accuracy"],metric["priority_accuracy"],metric["joint_accuracy"]),(50.0,0.0,0.0))
        self.assertEqual(metric["avg_elapsed_ms"],13)


class JobTests(unittest.TestCase):
    def test_run_receives_only_ticket_and_models(self):
        calls=[]
        def runner(ticket, models):
            calls.append((ticket,models))
            return compare_models(ticket,models)
        finished=Event()
        job=BatchJob(parse_csv(CSV),MODELS,runner,finished.set)
        job.start()
        self.assertTrue(finished.wait(3))
        snap=job.snapshot()
        self.assertEqual(snap["status"],"completed")
        self.assertEqual(snap["completed"],2)
        self.assertEqual(calls,[("Invoice, duplicate",["baseline"]),("Where are your hours?",["baseline"])])
        self.assertEqual(snap["summary"][0]["joint_accuracy"],100)

    def test_cancel_cooperative_and_slot_released(self):
        started=Event(); release=Event(); slot=BoundedSemaphore(1)
        def runner(ticket,models):
            started.set()
            if not release.wait(3):
                raise RuntimeError("test timeout")
            return compare_models(ticket,models)
        store=BatchStore()
        job=store.start(parse_csv(CSV),MODELS,runner,slot)
        self.assertTrue(started.wait(3))
        with self.assertRaises(RuntimeError):
            store.start(parse_csv(CSV),MODELS,runner,slot)
        job.request_cancel()
        release.set()
        wait_for(lambda:job.snapshot()["status"]!="running")
        job._thread.join(3)
        self.assertEqual(job.snapshot()["status"],"cancelled")
        self.assertEqual(job.snapshot()["completed"],1)
        self.assertTrue(slot.acquire(blocking=False))
        slot.release()


class BatchHTTPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server=make_server(0)
        cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown();cls.thread.join();cls.server.server_close()

    def req(self,method,path,payload=None,headers=None):
        client=http.client.HTTPConnection("127.0.0.1",self.server.server_port,timeout=3)
        try:
            client.request(method,path,body=json.dumps(payload) if payload is not None else None,
                           headers=headers if headers is not None else {"Content-Type":"application/json","X-Triage-Request":"1"})
            response=client.getresponse()
            return response.status,response.read()
        finally:
            client.close()

    def test_batch_assets(self):
        for path in ("/batch","/batch.js","/batch.css","/examples/batch-tickets.csv"):
            with self.subTest(path=path):
                code, body=self.req("GET",path)
                self.assertEqual(code,200);self.assertTrue(body)

    def test_validation_and_end_to_end_baseline(self):
        code,body=self.req("POST","/api/batch/validate",{"csv":CSV})
        self.assertEqual(code,200);self.assertEqual(json.loads(body)["total"],2)
        code,body=self.req("POST","/api/batch/start",{"csv":CSV,"models":["baseline"],"confirm_live":False})
        self.assertEqual(code,202)
        job=json.loads(body)["job_id"]
        results=[]
        def check():
            c,b=self.req("GET","/api/batch/"+job)
            self.assertEqual(c,200)
            results.append(json.loads(b))
            return results[-1]["status"]!="running"
        wait_for(check)
        snap=results[-1]
        self.assertEqual(snap["summary"][0]["joint_accuracy"],100)
        self.assertEqual(snap["completed"],2)

    def test_invalid_requests_do_not_start_batch(self):
        code,_=self.req("POST","/api/batch/start",{"csv":"bad","models":["baseline"],"confirm_live":False})
        self.assertEqual(code,400)
        code,_=self.req("POST","/api/batch/start",{"csv":CSV,"models":["openai"],"confirm_live":False})
        self.assertEqual(code,400)
        code,_=self.req("POST","/api/batch/validate",{"csv":CSV},headers={"Content-Type":"application/json"})
        self.assertEqual(code,403)
        code,_=self.req("GET","/api/batch/"+"0"*32)
        self.assertEqual(code,404)


if __name__=="__main__":
    unittest.main()
