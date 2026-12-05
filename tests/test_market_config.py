"""Settings that let one pipeline serve both the Dallas corridor and Pittsburgh (config_pittsburgh.json)."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.candidates import annual_tax_amount, in_place_rent, screen_listing, tax_rate_from_facts, unit_count
from src.financials import score_candidate
from src.geo import parse_geographies
from src.selection import top_with_city_cap


def listing(**over):
    base = {"price": 250000, "sqft": 2400, "beds": 6, "year_built": 1920, "city": "Pittsburgh", "zip": "15214",
            "property_type": "multi_family", "description": "Up/down duplex, both units rented."}
    return {**base, **over}


def screen(l, **over):
    kwargs = dict(max_price=450000, min_year_built=1900, exclude_patterns=[], allowed_zips={"15214"}, min_price=150000, max_units=4)
    return screen_listing(l, **{**kwargs, **over})


class TestUnitCount(unittest.TestCase):
    def test_reads_units_from_description(self):
        self.assertEqual(unit_count(listing(description="Brick triplex near the park")), 3)
        self.assertEqual(unit_count(listing(description="Two unit building, separate meters")), 2)
        self.assertEqual(unit_count(listing(description="Fourplex, fully leased")), 4)
        self.assertEqual(unit_count(listing(description="Duplex with room to add a 3 unit conversion")), 3)  # largest count named

    def test_unknown_and_single_family(self):
        self.assertIsNone(unit_count(listing(description="Investment property, great rents")))
        self.assertEqual(unit_count(listing(property_type="single_family", description="")), 1)


class TestPittsburghScreen(unittest.TestCase):
    def test_small_multis_pass_when_max_units_is_four(self):
        self.assertIsNone(screen(listing(description="Triplex, owner pays water")))
        self.assertEqual(screen(listing(description="Investment property")), "multi_family_units")
        self.assertEqual(screen(listing(description="Six unit apartment building")), "multi_family_units")

    def test_dallas_default_still_requires_a_strict_duplex(self):
        self.assertEqual(screen(listing(description="Triplex"), max_units=2), "multi_family_not_duplex")

    def test_price_floor_and_zip_list(self):
        self.assertEqual(screen(listing(price=120000)), "under_price")
        self.assertEqual(screen(listing(zip="15221")), "outside_zips")
        self.assertIsNone(screen(listing(), min_price=None))


class TestTaxFromBill(unittest.TestCase):
    DETAIL = {"details_sections": [{"category": "Other", "text": ["Annual Tax Amount: 3194", "County: Allegheny"]}]}

    def test_reads_annual_tax_amount(self):
        self.assertEqual(annual_tax_amount(self.DETAIL), 3194)
        self.assertIsNone(annual_tax_amount({}))

    def test_bill_carries_over_uses_bill_over_price(self):
        facts = {"tax_rate_pct": None, "annual_tax": 3194}
        self.assertAlmostEqual(tax_rate_from_facts(facts, 285000, {"bill_carries_over": True}), 1.121, places=3)
        self.assertIsNone(tax_rate_from_facts(facts, 285000, {}))  # Texas: bill/assessment rate only
        self.assertEqual(tax_rate_from_facts({"tax_rate_pct": 2.1, "annual_tax": 9000}, 300000, {}), 2.1)


class TestMudRoomIsNotAMud(unittest.TestCase):
    def test_mud_room_does_not_flag_a_district(self):
        from src.candidates import description_flags
        self.assertFalse(description_flags("Off the kitchen is a mud room and pantry")["mud_pid_mentioned"])
        self.assertFalse(description_flags("Large mudroom")["mud_pid_mentioned"])
        self.assertTrue(description_flags("Located in a MUD with low tax")["mud_pid_mentioned"])


class TestInPlaceRent(unittest.TestCase):
    def section(self, *texts):
        return {"details_sections": [{"category": "Multi-Unit Info", "text": list(texts)}]}

    def test_full_rent_roll_is_summed(self):
        d = self.section("Number of Units: 2", "Unit 1 Total Actual Rent: 1395", "Unit 2 Total Actual Rent: 1400")
        self.assertEqual(in_place_rent(d), 2795)

    def test_partial_rent_roll_is_ignored(self):
        self.assertIsNone(in_place_rent(self.section("Number of Units: 3", "Unit 1 Total Actual Rent: 850")))
        self.assertIsNone(in_place_rent({}))


class TestCompsWithoutBuildYear(unittest.TestCase):
    def test_missing_years_take_the_median_instead_of_dropping_the_comp(self):
        from src.rent_model import RentModel
        comps = [{"price": 1000 + 2 * s, "sqft": s, "beds": 2, "year_built": 1920 if s % 20 else None, "zip": "15214"} for s in range(600, 1600, 10)]
        self.assertEqual(RentModel(comps).n, len(comps))


class TestOwnerUtilities(unittest.TestCase):
    def test_utilities_cost_like_a_fixed_monthly_fee(self):
        a = {"down_payment_pct": 25, "loan_term_years": 30, "closing_cost_pct": 3, "vacancy_rate_pct": 5, "maintenance_rate_pct": 10,
             "management_fee": {"type": "percent", "value": 8}, "property_tax_rate_pct": 1.2, "home_insurance": {"type": "percent", "value": 0.5},
             "interest_rate_pct": 7.5}
        base = score_candidate({"price": 285000}, monthly_rent=2795, assumptions=a)
        paid = score_candidate({"price": 285000, "owner_utilities_monthly": 250}, monthly_rent=2795, assumptions=a)
        self.assertAlmostEqual(base["monthly_cash_flow"] - paid["monthly_cash_flow"], 250, places=1)
        self.assertLess(paid["breakeven_price"], base["breakeven_price"])


class TestCapByZip(unittest.TestCase):
    def test_caps_per_zip_when_every_home_is_in_one_city(self):
        items = [{"id": i, "city": "Pittsburgh", "zip": "15214" if i < 5 else "15226", "rank_score": 10 - i} for i in range(8)]
        self.assertEqual([p["id"] for p in top_with_city_cap(items, 5, 3, cap_by="zip")], [0, 1, 2, 5, 6])
        self.assertEqual([p["id"] for p in top_with_city_cap(items, 5, 3)], [0, 1, 2])  # by city, Pittsburgh fills after 3


class TestRentForSmallMultis(unittest.TestCase):
    def test_triplex_is_three_equal_units(self):
        from src.rent_model import RentModel
        comps = [{"price": 0.9 * s ** 0.8, "sqft": s, "beds": round(s / 600), "year_built": 1950, "zip": "15214"} for s in range(700, 2600, 15)]
        model = RentModel(comps)
        triplex = {"property_type": "multi_family", "units": 3, "beds": 6, "sqft": 2700, "year_built": 1950, "zip": "15214"}
        unit, _, _ = model.predict(2, 900, 1950, "15214")
        self.assertAlmostEqual(model.predict_listing(triplex)[0], 3 * unit, places=4)


class TestGeoAndConfigs(unittest.TestCase):
    def test_borough_suffix_is_stripped(self):
        geo = {"Incorporated Places": [{"NAME": "Dormont borough"}], "Unified School Districts": [{"NAME": "Keystone Oaks School District"}]}
        self.assertEqual(parse_geographies(geo)["place"], "Dormont")

    def test_pittsburgh_config_is_self_consistent(self):
        cfg = json.loads((ROOT / "config_pittsburgh.json").read_text())
        zips = [c.rsplit(" ", 1)[1] for c in cfg["cities"]]
        self.assertEqual(zips, cfg["allowed_zips"])
        self.assertEqual(set(zips), set(cfg["zip_labels"]))
        self.assertEqual(cfg["ranking"]["cap_by"], "zip")
        self.assertTrue(cfg["tax_actual_rules"]["bill_carries_over"])

    def test_dallas_config_keeps_its_defaults(self):
        cfg = json.loads((ROOT / "config.json").read_text())
        for key in ("allowed_zips", "region"):
            self.assertNotIn(key, cfg)
        self.assertNotIn("min_price", cfg["filters"])
        self.assertNotIn("cap_by", cfg["ranking"])


class TestCachedLocalComps(unittest.TestCase):
    def test_other_markets_rentals_are_left_out(self):
        from src.pipeline import cached_local_comps

        def rental(pid, state):
            return {"property_id": pid, "list_price": 1800, "sqft": 1200, "beds": 3, "address": {"state_code": state, "latitude": 1, "longitude": 1}}

        class FakeCaller:
            data = {"rentlocal_40.48_-80.04_1.0": [rental("pa1", "PA")], "rentlocal_33.10_-96.70_1.0": [rental("tx1", "TX")]}

            def fresh_labels(self, prefix, kind):
                return list(self.data)

            def read(self, label):
                return {"searchResults": self.data[label]}

        centers, comps = cached_local_comps(FakeCaller(), "PA", set())
        self.assertEqual([c["property_id"] for c in comps], ["pa1"])
        self.assertEqual(centers, [(40.48, -80.04)])


class TestTaxFloorAndUnits(unittest.TestCase):
    def test_floor_lifts_a_2012_bill_and_leaves_higher_ones(self):
        from src.pipeline import tax_floor
        rules = {"min_rate_after_sale_pct": 1.3}
        rate, source, floored = tax_floor(0.54, "actual", rules)
        self.assertEqual((rate, floored), (1.3, True))
        self.assertIn("0.54%", source)
        self.assertEqual(tax_floor(1.8, "actual", rules), (1.8, "actual", False))
        self.assertEqual(tax_floor(0.54, "actual", {}), (0.54, "actual", False))

    def test_floored_tax_follows_price_in_the_calculator(self):
        from src.breakdown import explorer_inputs
        cfg = json.loads((ROOT / "config_pittsburgh.json").read_text())
        home = {"price": 200000, "tax_rate_pct": 1.3, "estimated_monthly_rent": 2000, "rent_low": 1800, "rent_high": 2200, "year_built": 1920,
                "hoa_monthly": 0, "monthly_cash_flow": 0}
        self.assertTrue(explorer_inputs({**home, "tax_floored": True}, cfg)["tax_follows_price"])
        self.assertFalse(explorer_inputs(home, cfg)["tax_follows_price"])

    def test_mls_unit_count(self):
        from src.candidates import detail_units
        self.assertEqual(detail_units({"details_sections": [{"text": ["Number of Units: 4"]}]}), 4)
        self.assertIsNone(detail_units({}))


if __name__ == "__main__":
    unittest.main()
