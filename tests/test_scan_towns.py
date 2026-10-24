import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scan_towns import pick_samples, town_rows


def listing(pid, year, isd="A ISD", city="X"):
    return {"property_id": pid, "year_built": year, "isd": isd, "city": city, "lat": 33.0}


class TestPickSamples(unittest.TestCase):
    def test_only_established_uncached_homes_with_coordinates_and_at_most_per_group(self):
        homes = [listing(str(i), 2015) for i in range(10)] + [listing("new", 2026), {**listing("nocoord", 2015), "lat": None}]
        picks = pick_samples(homes, 3, 2023, already={"0"})
        ids = {p["property_id"] for p in picks}
        self.assertEqual(len(picks), 3)
        self.assertNotIn("new", ids)
        self.assertNotIn("nocoord", ids)
        self.assertNotIn("0", ids)

    def test_each_school_district_gets_its_own_sample_and_the_choice_is_deterministic(self):
        homes = [listing(f"a{i}", 2015, "A ISD") for i in range(5)] + [listing(f"b{i}", 2015, "B ISD") for i in range(5)]
        picks = pick_samples(homes, 2, 2023, set())
        self.assertEqual(sorted(p["isd"] for p in picks), ["A ISD", "A ISD", "B ISD", "B ISD"])
        self.assertEqual([p["property_id"] for p in picks], [p["property_id"] for p in pick_samples(homes, 2, 2023, set())])


class TestTownRows(unittest.TestCase):
    def home(self, city, cap, price=400000, rent=2600, discount=20.0, tax=2.0, coc=-3.0):
        return {"city": city, "cap_rate_pct": cap, "price": price, "estimated_monthly_rent": rent, "discount_needed_pct": discount,
                "tax_rate_pct": tax, "cash_on_cash_pct": coc}

    def test_towns_are_ranked_by_median_yield_and_count_homes_within_reach(self):
        scored = [self.home("A", 3.0), self.home("A", 4.0, discount=8.0), self.home("B", 5.0, discount=4.0), self.home("B", 7.0, discount=-2.0)]
        rows = town_rows(scored, {"a"}, 6.3)
        self.assertEqual([r["city"] for r in rows], ["B", "A"])
        b = rows[0]
        self.assertEqual((b["homes"], b["clear_bar"], b["within_10pct"]), (2, 1, 2))
        self.assertTrue(rows[1]["corridor"])
        self.assertEqual(b["p10_discount"], 0.0)       # a home already above break-even needs no discount


if __name__ == "__main__":
    unittest.main()
