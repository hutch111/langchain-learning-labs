import json
import unittest
from pathlib import Path
from unittest.mock import Mock

from pydantic import ValidationError
from ticket_triage.triage import TriageResult, demo_triage, triage_with_model


class TriageTests(unittest.TestCase):
    def test_synthetic_baseline_fixtures(self):
        path = Path(__file__).resolve().parents[1] / "examples" / "tickets.json"
        for row in json.loads(path.read_text()):
            with self.subTest(ticket=row["ticket"]):
                result = demo_triage(row["ticket"])
                self.assertEqual(result.category, row["category"])
                self.assertEqual(result.priority, row["priority"])
                self.assertTrue(result.needs_human_review)

    def test_empty_ticket_rejected(self):
        with self.assertRaisesRegex(ValueError, "empty"):
            demo_triage("   ")

    def test_oversized_ticket_rejected(self):
        with self.assertRaisesRegex(ValueError, "8,000"):
            demo_triage("a" * 8001)

    def test_invalid_category_rejected(self):
        with self.assertRaises(ValidationError):
            TriageResult(category="unknown", priority="low", summary="test",
                         suggested_action="review", needs_human_review=True)

    def test_long_summary_truncated(self):
        self.assertEqual(len(demo_triage("a" * 301).summary), 300)

    def test_model_path_with_mock(self):
        # No API access needed: isolate LangChain's interface and validate the result.
        model = Mock()
        stub = model.with_structured_output.return_value
        stub.invoke.return_value = {
            "category": "billing", "priority": "medium", "summary": "Invoice issue",
            "suggested_action": "Route to billing", "needs_human_review": False,
        }
        result = triage_with_model("Invoice issue", model)
        model.with_structured_output.assert_called_once_with(TriageResult, method="json_schema")
        messages = stub.invoke.call_args.args[0]
        self.assertEqual(messages[0].type, "system")
        self.assertEqual(messages[1].content, "Invoice issue")
        self.assertTrue(result.needs_human_review)


if __name__ == "__main__":
    unittest.main()
