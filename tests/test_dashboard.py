"""Server and comparison tests with no provider credentials or paid calls."""
import http.client
import json
import os
import threading
import unittest
from unittest.mock import patch

from ticket_triage.dashboard import compare_models, make_server, model_config, validate_request


class DashboardTests(unittest.TestCase):
    def test_invalid_model_ids(self):
        for models in ([], ["fake"], ["baseline", "baseline"], [1], "baseline"):
            with self.subTest(models=models), self.assertRaises(ValueError):
                validate_request({"ticket": "Test issue", "models": models})

    def test_validate_ticket_input(self):
        for ticket in (" ", 20, "x"*8001):
            with self.subTest(ticket=str(ticket)[:10]), self.assertRaises(ValueError):
                validate_request({"ticket": ticket, "models": ["baseline"]})

    def test_comparison_baseline(self):
        run = compare_models("The invoice contains a duplicate charge.", ["baseline"])
        row = run["results"][0]
        self.assertEqual(row["status"], "ok")
        self.assertEqual(row["result"]["category"], "billing")
        self.assertTrue(row["schema_valid"])
        self.assertTrue(row["result"]["needs_human_review"])

    @patch.dict(os.environ, {"OPENAI_API_KEY":"synthetic-test-secret"}, clear=True)
    def test_config_hides_secret(self):
        config = model_config()
        self.assertTrue(next(m["ready"] for m in config if m["id"]=="openai"))
        self.assertNotIn("synthetic-test-secret",json.dumps(config))

    @patch.dict(os.environ, {}, clear=True)
    def test_missing_key_is_safe(self):
        run = compare_models("Test issue", ["openai", "baseline"])
        self.assertEqual(run["results"][0]["status"],"error")
        self.assertEqual(run["results"][1]["status"],"ok")


class DashboardHTTPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = make_server(0)
        cls.thread = threading.Thread(target=cls.server.serve_forever,daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.thread.join()
        cls.server.server_close()

    def request(self, method, path, payload=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1",self.server.server_port,timeout=3)
        try:
            conn.request(method,path,body=json.dumps(payload) if payload is not None else None,
                headers=headers or {})
            response=conn.getresponse()
            return response.status,response.read()
        finally:
            conn.close()

    def test_config_and_home(self):
        code, body = self.request("GET","/")
        self.assertEqual(code,200)
        self.assertIn(b"Triage Lab",body)
        code, body = self.request("GET","/api/config")
        self.assertEqual(code,200)
        self.assertEqual(len(json.loads(body)["models"]),3)

    def test_post_baseline(self):
        code, body = self.request("POST","/api/triage",{"ticket":"I cannot login","models":["baseline"]},
            {"Content-Type":"application/json","X-Triage-Request":"1"})
        self.assertEqual(code,200)
        self.assertEqual(json.loads(body)["results"][0]["result"]["category"],"access")

    def test_no_cross_origin_posts(self):
        for headers in ({"Content-Type":"application/json"},
            {"Content-Type":"application/json","X-Triage-Request":"1","Origin":"https://example.org"}):
            code, _ = self.request("POST","/api/triage",{"ticket":"test","models":["baseline"]},headers)
            self.assertEqual(code,403)

    def test_disallowed_host(self):
        code, _ = self.request("GET","/api/config",headers={"Host":"example.org"})
        self.assertEqual(code,403)

    def test_private_file_not_served(self):
        code, _ = self.request("GET","/.env")
        self.assertEqual(code,404)

if __name__ == "__main__":
    unittest.main()
