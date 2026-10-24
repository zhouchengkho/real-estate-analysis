import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from city_scan import summarize_places


def home(city, price, rent, cap, coc, sqft=2000):
    return {"city": city, "price": price, "sqft": sqft, "estimated_monthly_rent": rent, "cap_rate_pct": cap, "cash_on_cash_pct": coc}


class TestSummarizePlaces(unittest.TestCase):
    def test_groups_by_city_counts_clearing_the_bar_and_flags_corridor(self):
        scored = [home("Celina", 400000, 2600, 3.5, -4.0), home("Celina", 300000, 2400, 6.8, 2.0), home("Princeton", 330000, 2400, 4.8, -2.0)]
        rows = {r["city"]: r for r in summarize_places(scored, {"celina"}, 6.3)}
        self.assertEqual(rows["Celina"]["homes"], 2)
        self.assertEqual(rows["Celina"]["clear_bar"], 1)
        self.assertTrue(rows["Celina"]["in_corridor"])
        self.assertFalse(rows["Princeton"]["in_corridor"])
        self.assertEqual(rows["Princeton"]["clear_bar"], 0)
        self.assertAlmostEqual(rows["Princeton"]["rent_to_price"], 2400 / 330000 * 100)
        self.assertEqual(rows["Celina"]["best_coc"], 2.0)

    def test_sorted_by_number_of_homes(self):
        scored = [home("A", 1, 1, 1, 1)] + [home("B", 1, 1, 1, 1)] * 3
        self.assertEqual([r["city"] for r in summarize_places(scored, set(), 6.3)], ["B", "A"])


if __name__ == "__main__":
    unittest.main()
