import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.geo import apply_geo, key, same_district
from src.neighborhoods import group_neighborhoods, neighbor_summary
from src.report import neighbors_text, render_html
from src.tax import assumed_tax_rate, observed_district_rates


def home(pid, lat, lon, isd="X ISD", score=0.0, **extra):
    return {"property_id": pid, "address": f"{pid} St", "price": 300000, "cash_on_cash_pct": score, "lat": lat, "lon": lon, "isd": isd, **extra}


class TestGroupNeighborhoods(unittest.TestCase):
    def test_homes_a_few_hundred_yards_apart_in_one_district_are_one_neighborhood(self):
        rows = [home("a", 33.0, -96.7), home("b", 33.002, -96.7), home("c", 33.003, -96.701)]
        groups = group_neighborhoods(rows, 0.75)
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0][0]["property_id"], "a")
        self.assertEqual([m["property_id"] for m in groups[0][1]], ["a", "b", "c"])

    def test_the_best_ranked_home_leads_and_far_homes_are_separate(self):
        rows = [home("best", 33.0, -96.7), home("near", 33.001, -96.7), home("far", 33.2, -96.7)]
        groups = group_neighborhoods(rows, 0.75)
        self.assertEqual([lead["property_id"] for lead, _ in groups], ["best", "far"])

    def test_a_different_school_district_makes_a_different_neighborhood(self):
        rows = [home("a", 33.0, -96.7, isd="McKinney ISD"), home("b", 33.001, -96.7, isd="Princeton ISD")]
        self.assertEqual(len(group_neighborhoods(rows, 0.75)), 2)

    def test_unknown_location_or_district_stands_alone(self):
        rows = [home("a", 33.0, -96.7), home("b", None, None), home("c", 33.001, -96.7, isd=None)]
        self.assertEqual(len(group_neighborhoods(rows, 0.75)), 3)

    def test_every_home_is_in_exactly_one_group(self):
        rows = [home(str(i), 33.0 + (i % 5) * 0.004, -96.7 + (i // 5) * 0.2) for i in range(20)]
        members = [m["property_id"] for _, group in group_neighborhoods(rows, 0.75) for m in group]
        self.assertEqual(sorted(members), sorted(r["property_id"] for r in rows))

    def test_radius_controls_the_grouping(self):
        rows = [home("a", 33.0, -96.7), home("b", 33.0145, -96.7)]       # about a mile apart
        self.assertEqual(len(group_neighborhoods(rows, 0.75)), 2)
        self.assertEqual(len(group_neighborhoods(rows, 1.25)), 1)

    def test_neighbor_summary_and_text(self):
        summary = neighbor_summary(home("n1", 33, -96, score=-3.2))
        self.assertEqual(summary["address"], "n1 St")
        text = neighbors_text({"neighbors": [summary, neighbor_summary(home("n2", 33, -96))]})
        self.assertIn("2 other homes for sale in this neighborhood: n1 St ($300,000), n2 St ($300,000)", text)
        self.assertEqual(neighbors_text({}), "")
        many = neighbors_text({"neighbors": [summary] * 6})
        self.assertIn("and 2 more", many)


class TestRelabeling(unittest.TestCase):
    def test_home_inside_princeton_limits_is_relabeled_princeton_with_its_true_district(self):
        listing = {"city": "McKinney", "lat": 33.2, "lon": -96.5}
        table = {key(33.2, -96.5): {"place": "Princeton", "isd": "McKinney Independent School District", "county": "Collin County", "tract": "T"}}
        apply_geo(listing, table)
        self.assertEqual((listing["city"], listing["postal_city"], listing["incorporated"]), ("Princeton", "McKinney", True))
        self.assertEqual(listing["isd"], "McKinney Independent School District")

    def test_unincorporated_home_keeps_its_postal_city_and_is_marked(self):
        listing = {"city": "Celina", "lat": 33.2, "lon": -96.5}
        apply_geo(listing, {key(33.2, -96.5): {"place": None, "isd": "Celina Independent School District", "county": "C", "tract": "T"}})
        self.assertEqual((listing["city"], listing["incorporated"]), ("Celina", False))

    def test_home_without_a_lookup_keeps_its_label_and_unknown_status(self):
        listing = {"city": "Celina", "lat": 33.2, "lon": -96.5}
        apply_geo(listing, {})
        self.assertEqual((listing["city"], listing["incorporated"], listing["isd"]), ("Celina", None, None))

    def test_district_names_match_across_spellings(self):
        self.assertTrue(same_district("Mckinney Independent School District", "McKinney Independent School District"))
        self.assertFalse(same_district(None, "X"))


class TestDistrictTax(unittest.TestCase):
    RULES = {"min_credible_rate_pct": 1.5, "max_year_built": 2023}

    def write_details(self, folder, name, lat, lon, tax, assessed, year=2015):
        detail = {"detail": {"details": {"year_built": year}, "address": {"latitude": lat, "longitude": lon},
                             "tax_history": [{"year": 2025, "tax": tax, "assessment": {"total": assessed}}]}}
        (folder / f"details_{name}.json").write_text(json.dumps(detail))

    def test_median_by_district_needs_enough_credible_established_homes(self):
        folder = Path(tempfile.mkdtemp())
        geo = {key(33.1, -96.7): {"isd": "A ISD"}, key(33.2, -96.7): {"isd": "B ISD"}}
        for i, rate in enumerate((1.75, 1.76, 1.77)):
            self.write_details(folder, f"a{i}", 33.1, -96.7, rate * 1000, 100000)
        self.write_details(folder, "b0", 33.2, -96.7, 1900, 100000)
        self.write_details(folder, "newbuild", 33.1, -96.7, 800, 100000, year=2026)      # new build: land-only tax, not credible
        self.write_details(folder, "tiny", 33.1, -96.7, 900, 100000)                     # 0.9%: below the credible floor
        self.assertEqual(observed_district_rates(folder, geo, self.RULES), {"A ISD": {"rate": 1.76, "n": 3}})

    def test_assumption_prefers_district_evidence_then_the_city_table(self):
        rates = {"A ISD": {"rate": 1.76, "n": 3}}
        self.assertEqual(assumed_tax_rate({"isd": "A ISD", "city": "McKinney"}, rates, {"McKinney": 1.85}, 2.1), (1.76, "district median of 3 resales"))
        self.assertEqual(assumed_tax_rate({"isd": "B ISD", "city": "McKinney"}, rates, {"McKinney": 1.85}, 2.1), (1.85, "city assumption"))
        self.assertEqual(assumed_tax_rate({"isd": None, "city": "Nowhere"}, rates, {}, 2.1), (2.1, "city assumption"))


class TestSchoolsInTheTrueDistrict(unittest.TestCase):
    def school(self, level, rating, miles, district):
        return {"funding_type": "public", "rating": rating, "distance_in_miles": miles, "education_levels": [level], "district": district}

    def test_nearest_school_overall_is_ignored_when_it_belongs_to_another_district(self):
        from src.location import school_profile
        detail = {"schools": [self.school("elementary", 1, 0.5, "Mckinney Independent School District"),
                              self.school("elementary", 6, 1.5, "Princeton Independent School District"),
                              self.school("middle", 7, 2.0, "Princeton Independent School District"),
                              self.school("high", 7, 2.5, "Princeton Independent School District")]}
        profile = school_profile(detail, isd="Princeton Independent School District")
        self.assertEqual((profile["elementary"], profile["middle"], profile["high"]), (6, 7, 7))
        self.assertTrue(profile["in_district"])
        self.assertEqual(school_profile(detail)["elementary"], 1)       # without the district, the old nearest-school behaviour

    def test_missing_level_in_the_district_falls_back_and_says_so(self):
        from src.location import school_profile
        detail = {"schools": [self.school("elementary", 5, 1.0, "X Independent School District"), self.school("high", 4, 3.0, "Y Independent School District")]}
        profile = school_profile(detail, isd="X Independent School District")
        self.assertEqual((profile["elementary"], profile["high"]), (5, 4))
        self.assertFalse(profile["in_district"])

    def test_blurb_uses_the_true_district_and_marks_unincorporated(self):
        from src.location import location_blurb
        text = location_blurb({"isd": "Princeton Independent School District", "incorporated": False,
                               "schools": {"elementary": 6, "middle": 7, "high": 7, "in_district": True}})
        self.assertIn("Princeton ISD, nearest rated schools 6/7/7", text)
        self.assertIn("outside city limits", text)


class TestCardShowsNeighbors(unittest.TestCase):
    def test_card_lists_the_other_homes_in_the_neighborhood(self):
        home_row = {"address": "1 Main St", "city": "Celina", "url": "https://x", "price": 300000, "beds": 4, "sqft": 2000, "estimated_monthly_rent": 2800,
                    "cap_rate_pct": 6.1, "cash_on_cash_pct": 1.0, "rent_low": 2500, "rent_high": 3100, "monthly_cash_flow": 10, "stress_cash_flow": -300,
                    "breakeven_price": 301000, "monthly_tax": 500.0, "monthly_insurance": 225.0, "discount_needed_pct": -0.3, "list_date": "2026-09-01T00:00:00Z", "year_built": 2025, "hoa_monthly": 50,
                    "tax_rate_pct": 2.0, "tax_source": "city assumption",
                    "neighbors": [{"address": "3 Main St", "price": 310000, "cash_on_cash_pct": 0.5}]}
        cfg = {"assumptions": {"down_payment_pct": 25, "interest_rate_pct": 7.5, "loan_term_years": 30, "vacancy_rate_pct": 5, "maintenance_rate_pct": 8,
                               "management_fee": {"type": "flat", "value": 120}}, "stress": {"vacancy_rate_pct": 7}}
        out = render_html([home_row], "f", cfg)
        self.assertIn("<b>Same neighborhood:</b>", out)
        self.assertIn("3 Main St ($310,000)", out)
        self.assertIn("1 more for sale nearby", out)


if __name__ == "__main__":
    unittest.main()
