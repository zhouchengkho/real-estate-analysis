import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.financials import score_candidate
from src.selection import check_with_real_data

ASSUMPTIONS = {
    "down_payment_pct": 25.0, "loan_term_years": 30, "closing_cost_pct": 3.0, "vacancy_rate_pct": 5.0, "maintenance_rate_pct": 8.0,
    "management_fee": {"type": "flat", "value": 120}, "property_tax_rate_pct": 1.85, "home_insurance_rate_pct": 0.9, "interest_rate_pct": 7.5,
}


def run(candidates, real_score, n=2, min_checked=2, max_checked=50):
    """real_score maps id -> the cushion the real data will reveal."""
    calls = []

    def get_facts(c):
        calls.append(c["id"])
        return real_score[c["id"]]

    checked, reason = check_with_real_data(
        candidates, shortlist_size=n, min_checked=min_checked, max_checked=max_checked, get_facts=get_facts,
        rescore=lambda c, facts: {**c, "rank_score": facts})
    return calls, checked, reason


class TestCheckWithRealData(unittest.TestCase):
    def test_checks_in_order_of_best_case_not_of_preliminary_score(self):
        # "c" looks poor on the preliminary score but has the highest ceiling, so it must be looked at first.
        candidates = [{"id": "a", "best_case_score": 3.0}, {"id": "b", "best_case_score": 2.0}, {"id": "c", "best_case_score": 9.0}]
        calls, _, _ = run(candidates, {"a": 1.0, "b": 0.5, "c": 8.0}, n=1, min_checked=1)
        self.assertEqual(calls[0], "c")

    def test_stops_once_nothing_left_can_beat_the_nth_best(self):
        candidates = [{"id": str(i), "best_case_score": 10 - i} for i in range(10)]  # ceilings 10, 9, ... 1
        real = {str(i): 10 - i - 1.0 for i in range(10)}  # each really lands 1 point under its ceiling
        calls, checked, reason = run(candidates, real, n=2, min_checked=2)
        self.assertEqual(reason, "bound")
        self.assertEqual(calls, ["0", "1", "2"])  # 3rd checked; next ceiling (7) is below the 2nd-best real (8)... stop
        self.assertLess(len(calls), 10)

    def test_no_skipped_listing_could_have_made_the_top_n(self):
        candidates = [{"id": str(i), "best_case_score": 10 - i} for i in range(10)]
        real = {str(i): 10 - i - 1.5 for i in range(10)}
        calls, checked, reason = run(candidates, real, n=3, min_checked=3)
        nth_best = sorted((c["rank_score"] for c in checked), reverse=True)[2]
        skipped_ceilings = [c["best_case_score"] for c in candidates if c["id"] not in calls]
        self.assertEqual(reason, "bound")
        self.assertTrue(all(ceiling < nth_best for ceiling in skipped_ceilings))

    def test_cap_is_reported_when_budget_runs_out_first(self):
        candidates = [{"id": str(i), "best_case_score": 10.0} for i in range(10)]
        calls, _, reason = run(candidates, {str(i): -5.0 for i in range(10)}, n=2, min_checked=2, max_checked=4)
        self.assertEqual((reason, len(calls)), ("cap", 4))

    def test_everything_checked_when_there_are_few_candidates(self):
        candidates = [{"id": "a", "best_case_score": 1.0}, {"id": "b", "best_case_score": 0.5}]
        calls, _, reason = run(candidates, {"a": 0.0, "b": 0.0}, n=5, min_checked=2)
        self.assertEqual((reason, sorted(calls)), ("exhausted", ["a", "b"]))


class TestBestCaseIsAnUpperBound(unittest.TestCase):
    def test_real_data_inside_the_believable_range_never_beats_the_best_case(self):
        listing = {"price": 360_000.0}
        best = score_candidate({**listing, "hoa_monthly": 0}, monthly_rent=3300.0, assumptions={**ASSUMPTIONS, "property_tax_rate_pct": 1.5})
        for tax in (1.5, 1.75, 1.85, 2.2, 3.0):
            for hoa in (0, 25, 50, 120):
                real = score_candidate({**listing, "hoa_monthly": hoa}, monthly_rent=3300.0, assumptions={**ASSUMPTIONS, "property_tax_rate_pct": tax})
                self.assertLessEqual(real["rent_cushion_pct"], best["rent_cushion_pct"])


if __name__ == "__main__":
    unittest.main()


class TestCityCap(unittest.TestCase):
    def test_cap_limits_any_one_city_and_keeps_rank_order(self):
        from src.selection import top_with_city_cap
        items = [{"id": i, "city": "Forney" if i < 6 else "Celina", "rank_score": 10 - i} for i in range(8)]
        picked = top_with_city_cap(items, 5, max_per_city=3)
        self.assertEqual([p["id"] for p in picked], [0, 1, 2, 6, 7])
        self.assertEqual(len(top_with_city_cap(items, 5)), 5)

    def test_search_keeps_checking_until_the_capped_list_is_full(self):
        candidates = [{"id": str(i), "city": "A" if i < 4 else "B", "best_case_score": 10 - i} for i in range(6)]
        calls = []

        def get_facts(c):
            calls.append(c["id"])
            return 10 - int(c["id"]) - 0.5

        checked, reason = check_with_real_data(candidates, shortlist_size=3, min_checked=3, max_checked=50, get_facts=get_facts,
                                               rescore=lambda c, f: {**c, "rank_score": f}, max_per_city=2)
        self.assertIn("4", calls)  # city A is full after two, so the bar is set by B homes
