import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.candidates import description_flags, screen_listing
from src.financials import score_candidate

ASSUMPTIONS = {
    "down_payment_pct": 20.0, "loan_term_years": 30, "closing_cost_pct": 3.0, "vacancy_rate_pct": 5.0,
    "maintenance_rate_pct": 5.0, "management_fee": {"type": "flat", "value": 0}, "property_tax_rate_pct": 1.2,
    "home_insurance_rate_pct": 0.8, "interest_rate_pct": 6.0,
}


class TestBreakevenRent(unittest.TestCase):
    def test_cash_flow_is_zero_at_breakeven_rent(self):
        candidate = {"price": 300_000.0, "hoa_monthly": 40}
        base = score_candidate(candidate, monthly_rent=2500.0, assumptions=ASSUMPTIONS)
        at_breakeven = score_candidate(candidate, monthly_rent=base["breakeven_rent"], assumptions=ASSUMPTIONS)
        self.assertAlmostEqual(at_breakeven["monthly_cash_flow"], 0, delta=0.05)

    def test_cushion_sign_matches_cash_flow_sign(self):
        candidate = {"price": 300_000.0}
        rich = score_candidate(candidate, monthly_rent=4000.0, assumptions=ASSUMPTIONS)
        poor = score_candidate(candidate, monthly_rent=1000.0, assumptions=ASSUMPTIONS)
        self.assertGreater(rich["rent_cushion_pct"], 0)
        self.assertLess(poor["rent_cushion_pct"], 0)


class TestDescriptionFlags(unittest.TestCase):
    def test_detects_mud_and_pid_as_whole_words(self):
        self.assertTrue(description_flags("Located in a MUD district")["mud_pid_mentioned"])
        self.assertTrue(description_flags("PID assessment applies")["mud_pid_mentioned"])
        self.assertFalse(description_flags("Beautiful muddy creek and a rapid stream")["mud_pid_mentioned"])

    def test_detects_tenant_occupied(self):
        self.assertTrue(description_flags("Investor Special - tenant in place")["tenant_occupied"])
        self.assertFalse(description_flags("Move-in ready home")["tenant_occupied"])


class TestSeniorCommunityScreen(unittest.TestCase):
    def test_55_plus_is_screened_out(self):
        listing = {"price": 300000, "sqft": 1800, "beds": 3, "year_built": 2018, "city": "Frisco",
                   "property_type": "single_family", "description": "Welcome to Frisco Lakes, a 55+ active adult community."}
        reason = screen_listing(listing, max_price=500000, min_year_built=2011, exclude_patterns=["55+"], allowed_cities={"frisco"})
        self.assertEqual(reason, "pattern:55+")


if __name__ == "__main__":
    unittest.main()


class TestCityFromHref(unittest.TestCase):
    def test_url_city_overrides_mailing_city(self):
        from src.candidates import city_from_href, parse_sale_listing
        href = "https://www.realtor.com/realestateandhomes-detail/416-Boot-Strap-Pl_Celina_TX_75009_M12345-67890"
        self.assertEqual(city_from_href(href), "Celina")
        listing = parse_sale_listing({"href": href, "address": {"city": "Weston", "postal_code": "75009"}})
        self.assertEqual((listing["city"], listing["address_city"]), ("Celina", "Weston"))

    def test_multi_word_city(self):
        from src.candidates import city_from_href
        self.assertEqual(city_from_href("https://x/1-A-St_Pilot-Point_TX_76258_M1-2"), "Pilot Point")

    def test_falls_back_to_address_city_without_url(self):
        from src.candidates import parse_sale_listing
        self.assertEqual(parse_sale_listing({"address": {"city": "Plano"}})["city"], "Plano")


class TestSamePlanAndIncentives(unittest.TestCase):
    def test_lender_incentives_detected(self):
        self.assertTrue(description_flags("Opendoor will contribute $5,000 towards a rate buy-down")["incentives_mentioned"])
        self.assertTrue(description_flags("Seller concessions available")["incentives_mentioned"])
        self.assertFalse(description_flags("Spacious kitchen and large yard")["incentives_mentioned"])


class TestBreakevenPrice(unittest.TestCase):
    def test_cash_flow_is_zero_at_breakeven_price(self):
        base = score_candidate({"price": 400_000.0, "hoa_monthly": 60}, monthly_rent=3000.0, assumptions=ASSUMPTIONS)
        at_price = score_candidate({"price": float(base["breakeven_price"]), "hoa_monthly": 60}, monthly_rent=3000.0, assumptions=ASSUMPTIONS)
        self.assertAlmostEqual(at_price["monthly_cash_flow"], 0, delta=1.0)

    def test_discount_needed_is_positive_when_cash_flow_negative(self):
        scored = score_candidate({"price": 600_000.0}, monthly_rent=2000.0, assumptions=ASSUMPTIONS)
        self.assertLess(scored["monthly_cash_flow"], 0)
        self.assertGreater(scored["discount_needed_pct"], 0)


class TestDiffRuns(unittest.TestCase):
    def test_detects_added_removed_and_repriced(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
        from diff_runs import diff
        old = {"1": {"price": "300000"}, "2": {"price": "250000"}, "3": {"price": "400000"}}
        new = {"1": {"price": "290000"}, "3": {"price": "400000"}, "4": {"price": "350000"}}
        added, removed, repriced = diff(old, new)
        self.assertEqual([r["price"] for r in added], ["350000"])
        self.assertEqual([r["price"] for r in removed], ["250000"])
        self.assertEqual(len(repriced), 1)


class TestFlatManagementFee(unittest.TestCase):
    def test_flat_fee_lowers_cash_flow_by_exactly_the_fee(self):
        candidate = {"price": 300_000.0, "hoa_monthly": 0}
        without = score_candidate(candidate, monthly_rent=2800.0, assumptions=ASSUMPTIONS)
        with_fee = score_candidate(candidate, monthly_rent=2800.0, assumptions={**ASSUMPTIONS, "management_fee": {"type": "flat", "value": 120}})
        self.assertAlmostEqual(without["monthly_cash_flow"] - with_fee["monthly_cash_flow"], 120, places=1)

    def test_breakevens_account_for_the_flat_fee(self):
        candidate = {"price": 300_000.0, "hoa_monthly": 0}
        a = {**ASSUMPTIONS, "management_fee": {"type": "flat", "value": 120}}
        base = score_candidate(candidate, monthly_rent=2800.0, assumptions=a)
        at_rent = score_candidate(candidate, monthly_rent=base["breakeven_rent"], assumptions=a)
        at_price = score_candidate({**candidate, "price": float(base["breakeven_price"])}, monthly_rent=2800.0, assumptions=a)
        self.assertAlmostEqual(at_rent["monthly_cash_flow"], 0, delta=0.5)
        self.assertAlmostEqual(at_price["monthly_cash_flow"], 0, delta=1.0)


class TestManagementFeeSetting(unittest.TestCase):
    def test_percent_fee_scales_with_rent_and_flat_fee_does_not(self):
        candidate = {"price": 300_000.0}
        pct = {**ASSUMPTIONS, "management_fee": {"type": "percent", "value": 10}}
        flat = {**ASSUMPTIONS, "management_fee": {"type": "flat", "value": 250}}
        zero = {**ASSUMPTIONS, "management_fee": {"type": "flat", "value": 0}}
        def cut(a, rent):
            return score_candidate(candidate, monthly_rent=rent, assumptions=zero)["monthly_cash_flow"] - score_candidate(candidate, monthly_rent=rent, assumptions=a)["monthly_cash_flow"]
        self.assertAlmostEqual(cut(pct, 2000.0), 200.0, places=1)
        self.assertAlmostEqual(cut(pct, 3000.0), 300.0, places=1)
        self.assertAlmostEqual(cut(flat, 2000.0), 250.0, places=1)
        self.assertAlmostEqual(cut(flat, 3000.0), 250.0, places=1)

    def test_breakevens_are_exact_for_a_percent_fee_too(self):
        a = {**ASSUMPTIONS, "management_fee": {"type": "percent", "value": 8}}
        base = score_candidate({"price": 300_000.0, "hoa_monthly": 40}, monthly_rent=2800.0, assumptions=a)
        at_rent = score_candidate({"price": 300_000.0, "hoa_monthly": 40}, monthly_rent=base["breakeven_rent"], assumptions=a)
        at_price = score_candidate({"price": float(base["breakeven_price"]), "hoa_monthly": 40}, monthly_rent=2800.0, assumptions=a)
        self.assertAlmostEqual(at_rent["monthly_cash_flow"], 0, delta=0.5)
        self.assertAlmostEqual(at_price["monthly_cash_flow"], 0, delta=1.0)

    def test_unknown_fee_type_is_rejected_loudly(self):
        from src.financials import management_terms
        with self.assertRaises(ValueError):
            management_terms({"management_fee": {"type": "weekly", "value": 5}})

    def test_description_reads_naturally_for_both_types(self):
        from src.financials import describe_management
        self.assertEqual(describe_management({"management_fee": {"type": "flat", "value": 120}}), "$120/month")
        self.assertEqual(describe_management({"management_fee": {"type": "percent", "value": 8}}), "8% of rent")


class TestAgeBasedMaintenance(unittest.TestCase):
    BRACKETS = [{"max_age": 3, "rate_pct": 4.0}, {"max_age": 8, "rate_pct": 8.0}, {"max_age": None, "rate_pct": 12.0}]

    def rate(self, year_built, **extra):
        from src.financials import maintenance_rate_pct
        a = {**ASSUMPTIONS, "maintenance_by_age": self.BRACKETS, "as_of_year": 2026, **extra}
        return maintenance_rate_pct(a, year_built)

    def test_bracket_boundaries(self):
        self.assertEqual([self.rate(y) for y in (2026, 2023, 2022, 2018, 2017, 2011)], [4.0, 4.0, 8.0, 8.0, 12.0, 12.0])

    def test_unknown_build_year_or_no_table_falls_back_to_flat_rate(self):
        from src.financials import maintenance_rate_pct
        self.assertEqual(self.rate(None), ASSUMPTIONS["maintenance_rate_pct"])
        self.assertEqual(maintenance_rate_pct(ASSUMPTIONS, 2014), ASSUMPTIONS["maintenance_rate_pct"])

    def test_older_house_has_lower_cash_flow_than_an_identical_new_one(self):
        a = {**ASSUMPTIONS, "maintenance_by_age": self.BRACKETS, "as_of_year": 2026}
        new = score_candidate({"price": 350_000.0, "year_built": 2025}, monthly_rent=3000.0, assumptions=a)
        old = score_candidate({"price": 350_000.0, "year_built": 2014}, monthly_rent=3000.0, assumptions=a)
        self.assertAlmostEqual(new["monthly_cash_flow"] - old["monthly_cash_flow"], 3000 * 0.08, places=1)
        self.assertGreater(new["rent_cushion_pct"], old["rent_cushion_pct"])

    def test_breakevens_use_the_age_specific_reserve(self):
        a = {**ASSUMPTIONS, "maintenance_by_age": self.BRACKETS, "as_of_year": 2026}
        base = score_candidate({"price": 350_000.0, "year_built": 2014, "hoa_monthly": 30}, monthly_rent=3000.0, assumptions=a)
        at_rent = score_candidate({"price": 350_000.0, "year_built": 2014, "hoa_monthly": 30}, monthly_rent=base["breakeven_rent"], assumptions=a)
        at_price = score_candidate({"price": float(base["breakeven_price"]), "year_built": 2014, "hoa_monthly": 30}, monthly_rent=3000.0, assumptions=a)
        self.assertAlmostEqual(at_rent["monthly_cash_flow"], 0, delta=0.5)
        self.assertAlmostEqual(at_price["monthly_cash_flow"], 0, delta=1.0)

    def test_description_lists_each_bracket(self):
        from src.financials import describe_maintenance
        text = describe_maintenance({**ASSUMPTIONS, "maintenance_by_age": self.BRACKETS})
        for piece in ("4% (up to 3 yrs)", "8% (4-8 yrs)", "12% (9+ yrs)"):
            self.assertIn(piece, text)


class TestInsuranceSetting(unittest.TestCase):
    def cut(self, setting, price=300_000.0):
        base = {**ASSUMPTIONS, "home_insurance": {"type": "flat", "value": 0}}
        zero = score_candidate({"price": price}, monthly_rent=2800.0, assumptions=base)["monthly_cash_flow"]
        got = score_candidate({"price": price}, monthly_rent=2800.0, assumptions={**ASSUMPTIONS, "home_insurance": setting})["monthly_cash_flow"]
        return zero - got

    def test_percent_scales_with_price_and_flat_does_not(self):
        self.assertAlmostEqual(self.cut({"type": "percent", "value": 1.2}, 300_000.0), 300_000 * 1.2 / 100 / 12, places=1)
        self.assertAlmostEqual(self.cut({"type": "percent", "value": 1.2}, 600_000.0), 600_000 * 1.2 / 100 / 12, places=1)
        self.assertAlmostEqual(self.cut({"type": "flat", "value": 180}, 300_000.0), 180.0, places=1)
        self.assertAlmostEqual(self.cut({"type": "flat", "value": 180}, 600_000.0), 180.0, places=1)

    def test_legacy_rate_key_still_works(self):
        legacy = score_candidate({"price": 300_000.0}, monthly_rent=2800.0, assumptions=ASSUMPTIONS)
        new = score_candidate({"price": 300_000.0}, monthly_rent=2800.0, assumptions={**ASSUMPTIONS, "home_insurance": {"type": "percent", "value": ASSUMPTIONS["home_insurance_rate_pct"]}})
        self.assertEqual(legacy["monthly_cash_flow"], new["monthly_cash_flow"])
        self.assertEqual(legacy["monthly_insurance"], new["monthly_insurance"])

    def test_breakevens_are_exact_for_a_flat_insurance(self):
        a = {**ASSUMPTIONS, "home_insurance": {"type": "flat", "value": 180}}
        base = score_candidate({"price": 300_000.0, "hoa_monthly": 40}, monthly_rent=2800.0, assumptions=a)
        at_rent = score_candidate({"price": 300_000.0, "hoa_monthly": 40}, monthly_rent=base["breakeven_rent"], assumptions=a)
        at_price = score_candidate({"price": float(base["breakeven_price"]), "hoa_monthly": 40}, monthly_rent=2800.0, assumptions=a)
        self.assertAlmostEqual(at_rent["monthly_cash_flow"], 0, delta=0.5)
        self.assertAlmostEqual(at_price["monthly_cash_flow"], 0, delta=1.0)

    def test_unknown_type_is_rejected_and_description_reads_naturally(self):
        from src.financials import describe_insurance, insurance_terms
        with self.assertRaises(ValueError):
            insurance_terms({"home_insurance": {"type": "weekly", "value": 5}})
        self.assertEqual(describe_insurance({"home_insurance": {"type": "percent", "value": 0.9}}), "0.9% of price")
        self.assertEqual(describe_insurance({"home_insurance": {"type": "flat", "value": 180}}), "$180/month")
