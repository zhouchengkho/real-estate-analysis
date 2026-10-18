import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.candidates import collapse_clones, description_flags, screen_listing
from src.financials import score_candidate

ASSUMPTIONS = {
    "down_payment_pct": 20.0, "loan_term_years": 30, "closing_cost_pct": 3.0, "vacancy_rate_pct": 5.0,
    "maintenance_rate_pct": 5.0, "management_rate_pct": 0.0, "property_tax_rate_pct": 1.2,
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


class TestCollapseClones(unittest.TestCase):
    def test_identical_builder_homes_collapse_with_count(self):
        homes = [{"city": "Celina", "beds": 3, "sqft": 1451, "price": 264999, "address": a} for a in ("1807", "1824", "1800")]
        homes.append({"city": "Celina", "beds": 4, "sqft": 1630, "price": 279999, "address": "other"})
        collapsed = collapse_clones(homes)
        self.assertEqual(len(collapsed), 2)
        self.assertEqual(collapsed[0]["clone_count"], 3)
        self.assertEqual(collapsed[0]["address"], "1807")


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
    def test_same_plan_keeps_best_ranked_and_counts_siblings(self):
        from src.candidates import collapse_same_plan
        d = "Perennially popular, the Masters boasts everything you could want in a home"
        ranked = [{"city": "McKinney", "beds": 5, "description": d, "address": "best"},
                  {"city": "McKinney", "beds": 5, "description": d, "address": "sibling"},
                  {"city": "McKinney", "beds": 4, "description": "A different plan entirely, with other features"}]
        out = collapse_same_plan(ranked)
        self.assertEqual([o["address"] for o in out[:1]], ["best"])
        self.assertEqual((len(out), out[0]["same_plan_count"]), (2, 2))

    def test_lender_incentives_detected(self):
        self.assertTrue(description_flags("Opendoor will contribute $5,000 towards a rate buy-down")["incentives_mentioned"])
        self.assertTrue(description_flags("Seller concessions available")["incentives_mentioned"])
        self.assertFalse(description_flags("Spacious kitchen and large yard")["incentives_mentioned"])
