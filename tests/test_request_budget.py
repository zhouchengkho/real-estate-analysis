import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.request_budget import BudgetExceeded, RequestBudget


class TestRequestBudget(unittest.TestCase):
    def test_vendor_limit_survives_a_restart(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "budget.json"
            first = RequestBudget(path, 250)
            first.consume(1)
            first.reconcile({"limit": 4250, "remaining": 3900})
            second = RequestBudget(path, 250)
            self.assertEqual(second.monthly_limit, 4250)
            second.consume(1)  # 350 used already, well over the configured 250
            self.assertEqual(second.remaining(), 3899)

    def test_default_limit_still_blocks_without_vendor_info(self):
        with tempfile.TemporaryDirectory() as d:
            budget = RequestBudget(Path(d) / "budget.json", 2)
            budget.consume(2)
            with self.assertRaises(BudgetExceeded):
                budget.consume(1)


if __name__ == "__main__":
    unittest.main()
