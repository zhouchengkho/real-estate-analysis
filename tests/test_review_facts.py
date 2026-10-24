import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.review_facts import build_review_facts, home_notes

CFG = {
    "filters": {"max_price": 500000},
    "assumptions": {"maintenance_rate_pct": 8.0, "as_of_year": 2026,
                    "maintenance_by_age": [{"max_age": 3, "rate_pct": 4.0}, {"max_age": 8, "rate_pct": 8.0}, {"max_age": None, "rate_pct": 12.0}]},
}


def home(**over):
    base = {"address": "1 Main St", "city": "McKinney", "price": 350000, "year_built": 2020, "is_new_construction": False, "description": "Nice home.",
            "hoa_source": "actual", "hoa_monthly": 50, "tax_source": "actual", "tax_rate_pct": 1.9, "monthly_cash_flow": -100,
            "stress_cash_flow": -400, "breakeven_price": 330000, "days_listed": 60, "price_reduced_amount": 5000}
    return {**base, **over}


class TestHomeNotes(unittest.TestCase):
    def test_clean_resale_has_no_cautions(self):
        self.assertEqual(home_notes(home(), CFG), [])

    def test_unfinished_looking_new_build_is_flagged_but_move_in_ready_is_not(self):
        flagged = home_notes(home(is_new_construction=True, year_built=2026, description="The Masters plan boasts a game room."), CFG)
        self.assertTrue(any("completion unverified" in n for n in flagged))
        ready = home_notes(home(is_new_construction=True, year_built=2026, description="Quick move-in home available now."), CFG)
        self.assertFalse(any("completion" in n for n in ready))

    def test_new_build_from_an_earlier_year_or_saying_built_in_is_not_flagged(self):
        last_year = home(is_new_construction=True, year_built=2025, description="Spacious two-story with an office.")
        self.assertFalse(any("completion" in n for n in home_notes(last_year, CFG)))
        says_built = home(is_new_construction=True, year_built=2026, description="Built in 2026 by Acme Homes on a corner lot.")
        self.assertFalse(any("completion" in n for n in home_notes(says_built, CFG)))

    def test_assumed_hoa_and_tax_are_called_out(self):
        notes = home_notes(home(hoa_source="assumed", tax_source="city assumption", tax_rate_pct=1.85), CFG)
        self.assertTrue(any("HOA is assumed" in n for n in notes))
        self.assertTrue(any("1.85% assumption (city assumption)" in n for n in notes))

    def test_ceiling_incentive_plan_mud_tenant_and_estimate_gap(self):
        notes = " | ".join(home_notes(home(price=499999, incentives_mentioned=True, neighbors=[{}, {}, {}], mud_pid_mentioned=True,
                                           tenant_occupied=True, estimate_gap_pct=31.5), CFG))
        for expected in ("budget ceiling", "lender-tied incentive", "3 other homes for sale in the same neighborhood", "MUD/PID", "tenant or lease", "+32%"):
            self.assertIn(expected, notes)

    def test_old_home_mentions_the_raised_repair_reserve(self):
        notes = home_notes(home(year_built=2014), CFG)
        self.assertTrue(any("12 years old" in n and "12% of rent" in n for n in notes))
        self.assertFalse(any("repair reserve" in n for n in home_notes(home(year_built=2019), CFG)))


class TestBuildReviewFacts(unittest.TestCase):
    def test_counts_positive_homes_and_worst_case_range(self):
        shortlist = [home(address="A", monthly_cash_flow=175, stress_cash_flow=-150), home(address="B", stress_cash_flow=-495)]
        text = build_review_facts(shortlist, CFG)
        self.assertIn("1 of 2 homes cash-flow in the base case: A (+$175/month)", text)
        self.assertIn("from -$495 to -$150 a month", text)

    def test_none_positive_phrasing(self):
        self.assertIn("None of the 1 homes cash-flow", build_review_facts([home()], CFG))

    def test_every_home_gets_a_fact_line_with_days_and_zero_cash_flow_price(self):
        text = build_review_facts([home(address="Alpha"), home(address="Beta")], CFG)
        self.assertIn("1. Alpha, McKinney: built 2020, listed 60 days, price cut $5,000", text)
        self.assertIn("2. Beta", text)
        self.assertIn("zero at $330,000 versus $350,000 list", text)


if __name__ == "__main__":
    unittest.main()


class TestNewRuleBasedChecks(unittest.TestCase):
    def test_bedroom_count_in_text(self):
        from src.candidates import description_bedroom_count as n
        self.assertEqual(n("4 bedrooms, 3.5 baths, a dedicated office (or 5th bedroom)"), 4)
        self.assertEqual(n("This 5-bedroom home"), 5)
        self.assertEqual(n("Welcome to a four bedroom, three bath"), 4)
        self.assertEqual(n("two bedrooms downstairs and a 6 bedroom total"), 6)
        self.assertIsNone(n("Spacious home with an office"))

    def test_motivated_seller_wording(self):
        from src.candidates import description_flags
        self.assertTrue(description_flags("***MOTIVATED SELLER*** Welcome")["motivated_seller"])
        self.assertTrue(description_flags("Priced to sell, bring offers")["motivated_seller"])
        self.assertFalse(description_flags("Lovely quiet street")["motivated_seller"])
        self.assertFalse(description_flags("Priced competitively for a quick sale, this spacious home")["motivated_seller"])

    def test_bedroom_mismatch_is_flagged_only_when_text_counts_fewer(self):
        mismatch = home_notes(home(beds=5, description="4 bedrooms plus an office (or 5th bedroom)"), CFG)
        self.assertTrue(any("counts 4 bedrooms but the listing says 5" in n for n in mismatch))
        self.assertFalse(any("bedrooms" in n for n in home_notes(home(beds=5, description="A 5 bedroom home"), CFG)))
        self.assertFalse(any("bedrooms" in n for n in home_notes(home(beds=4, description="Five bedrooms"), CFG)))

    def test_priced_far_above_the_value_estimate(self):
        notes = home_notes(home(price=447990, realtor_estimate=346300), CFG)
        self.assertTrue(any("29% above Realtor's own value estimate" in n for n in notes))
        self.assertFalse(any("above Realtor" in n for n in home_notes(home(price=350000, realtor_estimate=340000), CFG)))

    def test_motivated_seller_note(self):
        self.assertTrue(any("motivated seller" in n for n in home_notes(home(motivated_seller=True), CFG)))


class TestLocalRentNote(unittest.TestCase):
    def test_large_local_shift_is_reported_and_thin_evidence_is_called_out(self):
        strong = home_notes(home(local_rent_adjust_pct=-5.4, local_rent_evidence=4.5), CFG)
        self.assertTrue(any("moved -5% by nearby rentals" in n and "thin" not in n for n in strong))
        thin = home_notes(home(local_rent_adjust_pct=9.8, local_rent_evidence=1.0), CFG)
        self.assertTrue(any("+10%" in n and "thin evidence" in n for n in thin))

    def test_small_or_missing_shift_is_not_mentioned(self):
        self.assertFalse(any("nearby rentals" in n for n in home_notes(home(local_rent_adjust_pct=2.0, local_rent_evidence=3.0), CFG)))
        self.assertFalse(any("nearby rentals" in n for n in home_notes(home(), CFG)))


class TestValueEffectNote(unittest.TestCase):
    def test_large_value_effect_is_reported_with_its_source(self):
        estimate = home_notes(home(rent_value_effect_pct=-10.3, value_source="estimate"), CFG)
        self.assertTrue(any("moved -10% by this home's value (Realtor's value estimate)" in n for n in estimate))
        listed = home_notes(home(rent_value_effect_pct=-7.0, value_source="list price"), CFG)
        self.assertTrue(any("list price (no Realtor value estimate)" in n for n in listed))

    def test_small_or_missing_effect_is_not_mentioned(self):
        self.assertFalse(any("by this home's value" in n for n in home_notes(home(rent_value_effect_pct=-3.0), CFG)))
        self.assertFalse(any("by this home's value" in n for n in home_notes(home(), CFG)))


class TestOfflineMode(unittest.TestCase):
    def test_offline_refuses_to_spend_a_credit_but_reads_the_cache(self):
        import json, tempfile
        from src.pipeline import Caller
        cache = Path(tempfile.mkdtemp())
        ttl = {"sale": 1}
        calls = []
        class Budget:
            def consume(self, n): calls.append("consume")
            def reconcile(self, ci): pass
        caller = Caller(Budget(), cache, refresh=False, ttl_days=ttl, offline=True)
        with self.assertRaises(SystemExit) as ctx:
            caller.call("sale", "missing", lambda: ({}, None))
        self.assertIn("would spend an API credit", str(ctx.exception))
        (cache / "present.json").write_text(json.dumps({"ok": 1}))
        self.assertEqual(caller.call("sale", "present", lambda: self.fail("must not call")), {"ok": 1})
        self.assertEqual(calls, [])
