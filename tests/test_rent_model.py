import sys
import math
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.candidates import screen_listing
from src.rent_model import estimate_listing_rent, estimate_rent, usable_comps


def comp(rent, beds, sqft):
    return {"price": rent, "beds": beds, "sqft": sqft}


class TestEstimateRent(unittest.TestCase):
    def test_prefers_same_beds_and_similar_size(self):
        comps = [comp(2000, 3, 1500)] * 4 + [comp(3500, 3, 3000)] * 4
        rent, method, n = estimate_rent(3, 1500, comps)
        self.assertEqual((rent, method, n), (2000, "beds+sqft", 4))

    def test_small_home_with_big_house_comps_is_scaled_down(self):
        comps = [comp(3000, 4, 2800)] * 5
        rent, method, _ = estimate_rent(4, 1400, comps)
        self.assertEqual(method, "beds(size-adjusted)")
        self.assertLess(rent, 2400)

    def test_returns_none_without_enough_comps(self):
        self.assertEqual(estimate_rent(3, 1500, [comp(2000, 3, 1500)]), (None, "no_estimate", 0))

    def test_duplex_is_two_half_size_units(self):
        comps = [comp(1200, 2, 900)] * 5
        duplex = {"property_type": "multi_family", "beds": 4, "sqft": 1800}
        rent, method, _ = estimate_listing_rent(duplex, comps)
        self.assertEqual(rent, 2400)
        self.assertTrue(method.startswith("duplex:"))

    def test_usable_comps_drops_junk(self):
        comps = [comp(100, 2, 900), comp(2000, 2, 900), comp(2000, None, 900), comp(2000, 2, 100)]
        self.assertEqual(len(usable_comps(comps)), 1)


class TestScreenListing(unittest.TestCase):
    def base(self, **over):
        listing = {"price": 300000, "sqft": 1800, "beds": 3, "year_built": 2018, "city": "Plano",
                   "property_type": "single_family", "description": "Nice house."}
        return {**listing, **over}

    def screen(self, listing, **over):
        kwargs = dict(max_price=500000, min_year_built=2011, exclude_patterns=["auction"], allowed_cities={"plano"})
        return screen_listing(listing, **{**kwargs, **over})

    def test_clean_listing_passes(self):
        self.assertIsNone(self.screen(self.base()))

    def test_lot_with_no_bedrooms_is_rejected(self):
        self.assertEqual(self.screen(self.base(beds=None)), "no_beds")

    def test_auction_description_is_rejected(self):
        self.assertEqual(self.screen(self.base(description="Live AUCTION Friday")), "pattern:auction")

    def test_outside_corridor_is_rejected(self):
        self.assertEqual(self.screen(self.base(city="Princeton")), "outside_corridor")

    def test_multi_family_requires_duplex_only(self):
        self.assertEqual(self.screen(self.base(property_type="multi_family", description="Fourplex downtown")), "multi_family_not_duplex")
        self.assertIsNone(self.screen(self.base(property_type="multi_family", description="Great duplex investment")))
        self.assertEqual(self.screen(self.base(property_type="multi_family", description="Duplex next to a triplex")), "multi_family_not_duplex")

    def test_future_year_built_is_rejected(self):
        self.assertEqual(self.screen(self.base(year_built=2027)), "future_year_built")


if __name__ == "__main__":
    unittest.main()


class TestExtractDetailFacts(unittest.TestCase):
    def test_uses_most_recent_year_and_computes_rate_on_assessment(self):
        from src.candidates import extract_detail_facts
        detail = {"detail": {"hoa_fee": 53, "tax_history": [
            {"year": 2024, "tax": 100, "assessment": {"total": 10000}},
            {"year": 2026, "tax": 6376, "assessment": {"total": 339560}}]}}
        facts = extract_detail_facts(detail)
        self.assertEqual(facts["hoa_monthly"], 53.0)
        self.assertAlmostEqual(facts["tax_rate_pct"], 1.878, places=3)

    def test_missing_data_returns_none(self):
        from src.candidates import extract_detail_facts
        self.assertEqual(extract_detail_facts({"detail": {}}), {"hoa_monthly": None, "tax_rate_pct": None, "annual_tax": None, "in_place_rent": None, "units": None, "first_listed": None, "peak_price": None, "assessed_value": None})


class TestRentModel(unittest.TestCase):
    def comps(self):
        import random
        rng = random.Random(1)
        out = []
        for _ in range(300):
            sqft = rng.uniform(1000, 3500)
            zip_code = rng.choice(["75069", "75071"])
            rent = 0.9 * sqft ** 0.8 * (1.15 if zip_code == "75071" else 1.0) * rng.uniform(0.95, 1.05)
            out.append({"price": rent, "sqft": sqft, "beds": round(sqft / 700), "year_built": 2020, "zip": zip_code})
        return out

    def test_learns_size_and_zip_effects(self):
        from src.rent_model import RentModel
        model = RentModel(self.comps())
        low_zip, _, _ = model.predict(3, 2000, 2020, "75069")
        high_zip, _, _ = model.predict(3, 2000, 2020, "75071")
        self.assertGreater(high_zip, low_zip * 1.08)
        small, _, _ = model.predict(2, 1200, 2020, "75069")
        large, _, _ = model.predict(4, 2800, 2020, "75069")
        self.assertGreater(large, small * 1.3)

    def test_interval_brackets_median(self):
        from src.rent_model import RentModel
        mid, low, high = RentModel(self.comps()).predict(3, 2000, 2020, "75069")
        self.assertLess(low, mid)
        self.assertGreater(high, mid)

    def test_unseen_zip_still_predicts(self):
        from src.rent_model import RentModel
        model = RentModel(self.comps())
        unseen, _, _ = model.predict(3, 2000, 2020, "99999")
        low_zip, _, _ = model.predict(3, 2000, 2020, "75069")
        high_zip, _, _ = model.predict(3, 2000, 2020, "75071")
        self.assertTrue(low_zip < unseen < high_zip)

    def test_duplex_doubles_a_half_size_unit(self):
        from src.rent_model import RentModel
        model = RentModel(self.comps())
        duplex = {"property_type": "multi_family", "beds": 4, "sqft": 2400, "year_built": 2020, "zip": "75069"}
        unit, _, _ = model.predict(2, 1200, 2020, "75069")
        self.assertAlmostEqual(model.predict_listing(duplex)[0], 2 * unit, places=4)


class TestSpatialPockets(unittest.TestCase):
    SPATIAL = {"bandwidth_miles": 0.25, "shrink": 1.0}

    def comps(self):
        """Homes identical on size/age/ZIP; the ones near (33.0, -96.7) rent 20% higher than the base pattern."""
        out = []
        for i in range(40):
            near = i < 10
            lat = 33.0 + (i * 0.0005 if near else 0.2 + i * 0.001)
            out.append({"price": 2000 * (1.2 if near else 1.0), "sqft": 1800 + (i % 4) * 50, "beds": 3, "year_built": 2020, "zip": "75001",
                        "lat": lat, "lon": -96.7, "address": f"{i} Main St"})
        return out

    def test_home_in_a_pocket_gets_a_higher_rent_than_the_plain_model(self):
        from src.rent_model import RentModel
        plain, pocket = RentModel(self.comps()), RentModel(self.comps(), spatial=self.SPATIAL)
        home = {"property_type": "single_family", "beds": 3, "sqft": 1800, "year_built": 2020, "zip": "75001", "lat": 33.002, "lon": -96.7, "address": "new"}
        self.assertGreater(pocket.predict_listing(home)[0], plain.predict_listing(home)[0] * 1.02)

    def test_home_far_from_any_comp_is_unchanged(self):
        from src.rent_model import RentModel
        plain, pocket = RentModel(self.comps()), RentModel(self.comps(), spatial=self.SPATIAL)
        home = {"property_type": "single_family", "beds": 3, "sqft": 1800, "year_built": 2020, "zip": "75001", "lat": 34.5, "lon": -96.7, "address": "far"}
        self.assertAlmostEqual(pocket.predict_listing(home)[0], plain.predict_listing(home)[0], places=6)

    def test_missing_coordinates_or_no_spatial_setting_leaves_rent_alone(self):
        from src.rent_model import RentModel
        plain, pocket = RentModel(self.comps()), RentModel(self.comps(), spatial=self.SPATIAL)
        home = {"property_type": "single_family", "beds": 3, "sqft": 1800, "year_built": 2020, "zip": "75001", "address": "x"}
        self.assertAlmostEqual(pocket.predict_listing(home)[0], plain.predict_listing(home)[0], places=6)

    def test_the_same_address_is_not_used_as_its_own_neighbour(self):
        from src.rent_model import RentModel
        pocket = RentModel(self.comps(), spatial=self.SPATIAL)
        adj_other, _ = pocket.local_adjustment(33.0, -96.7, "somewhere else")
        adj_same, _ = pocket.local_adjustment(33.0, -96.7, "0 Main St")
        self.assertNotEqual(round(adj_other, 6), round(adj_same, 6))

    def test_band_scales_with_the_adjustment(self):
        from src.rent_model import RentModel
        pocket = RentModel(self.comps(), spatial=self.SPATIAL)
        home = {"property_type": "single_family", "beds": 3, "sqft": 1800, "year_built": 2020, "zip": "75001", "lat": 33.002, "lon": -96.7, "address": "new"}
        mid, low, high = pocket.predict_listing(home)
        self.assertLess(low, mid)
        self.assertGreater(high, mid)


class TestZipPremium(unittest.TestCase):
    def test_pricier_zip_has_positive_premium_and_sparse_zip_is_none(self):
        from src.rent_model import RentModel
        comps = []
        for i in range(60):
            rich = i % 2 == 0
            comps.append({"price": 2000 * (1.2 if rich else 1.0), "sqft": 1800 + (i % 5) * 40, "beds": 3, "year_built": 2020,
                          "zip": "75001" if rich else "75002", "lat": 33.0, "lon": -96.7, "address": f"{i} A St"})
        comps.append({"price": 2500, "sqft": 1800, "beds": 3, "year_built": 2020, "zip": "75003", "lat": 33.0, "lon": -96.7, "address": "x"})
        model = RentModel(comps)
        self.assertGreater(model.zip_premium_pct("75001"), 5)
        self.assertLess(model.zip_premium_pct("75002"), -5)
        self.assertIsNone(model.zip_premium_pct("75003"))


class TestValueEstimateAndRobustFit(unittest.TestCase):
    def comps(self, outliers=0):
        import random
        rng = random.Random(4)
        out = []
        for i in range(200):
            sqft = rng.uniform(1200, 3000)
            value = sqft * rng.uniform(150, 260)             # an independent quality signal
            rent = 0.011 * value ** 0.9 * rng.uniform(0.97, 1.03)
            out.append({"price": rent, "sqft": sqft, "beds": 3, "year_built": 2020, "zip": "75001", "realtor_estimate": value, "lat": 33.0, "lon": -96.7, "address": f"{i} A"})
        for i in range(outliers):
            out[i]["price"] *= 3.0
        return out

    def test_value_estimate_raises_rent_for_a_pricier_home_of_the_same_size(self):
        from src.rent_model import RentModel
        model = RentModel(self.comps(), use_value=True)
        cheap, _, _ = model.predict(3, 2000, 2020, "75001", 2000 * 150)
        pricey, _, _ = model.predict(3, 2000, 2020, "75001", 2000 * 260)
        self.assertGreater(pricey, cheap * 1.15)

    def test_without_the_option_the_value_estimate_is_ignored(self):
        from src.rent_model import RentModel
        model = RentModel(self.comps())
        self.assertEqual(model.predict(3, 2000, 2020, "75001", 300000)[0], model.predict(3, 2000, 2020, "75001", 600000)[0])
        self.assertEqual(model.value_effect_pct({"realtor_estimate": 600000, "property_type": "single_family"}), 0.0)

    def test_missing_value_is_imputed_with_the_median_and_zip_premium_still_works(self):
        from src.rent_model import RentModel
        model = RentModel(self.comps(), use_value=True)
        self.assertAlmostEqual(model.predict(3, 2000, 2020, "75001", None)[0], model.predict(3, 2000, 2020, "75001", model.value_median)[0], places=6)
        self.assertIsNone(model.zip_premium_pct("75999"))
        self.assertAlmostEqual(model.zip_premium_pct("75001"), 0.0, places=6)

    def test_value_effect_is_signed_by_whether_value_is_above_the_median(self):
        from src.rent_model import RentModel
        model = RentModel(self.comps(), use_value=True)
        home = {"property_type": "single_family"}
        self.assertGreater(model.value_effect_pct({**home, "realtor_estimate": model.value_median * 1.3}), 5)
        self.assertLess(model.value_effect_pct({**home, "realtor_estimate": model.value_median * 0.7}), -5)

    def test_robust_fit_resists_wildly_overpriced_listings(self):
        from src.rent_model import RentModel
        clean = RentModel(self.comps(), robust=True).predict(3, 2000, 2020, "75001", 400000)[0]
        dirty_l2 = RentModel(self.comps(outliers=15)).predict(3, 2000, 2020, "75001", 400000)[0]
        dirty_l1 = RentModel(self.comps(outliers=15), robust=True).predict(3, 2000, 2020, "75001", 400000)[0]
        self.assertLess(abs(dirty_l1 / clean - 1), abs(dirty_l2 / clean - 1))
        self.assertLess(abs(dirty_l1 / clean - 1), 0.05)

    def test_band_is_the_median_absolute_residual_scaled_by_band_scale(self):
        from src.rent_model import RentModel
        narrow, wide = RentModel(self.comps()), RentModel(self.comps(), band_scale=1.5)
        self.assertAlmostEqual(wide.sigma / narrow.sigma, 1.5, places=6)
        mid, low, high = narrow.predict(3, 2000, 2020, "75001")
        self.assertAlmostEqual(math.log(mid / low), math.log(high / mid), places=6)

    def test_duplex_uses_half_the_value_for_each_unit(self):
        from src.rent_model import RentModel
        model = RentModel(self.comps(), use_value=True)
        duplex = {"property_type": "multi_family", "beds": 4, "sqft": 3000, "year_built": 2020, "zip": "75001", "realtor_estimate": 800000}
        unit = model.predict(2, 1500, 2020, "75001", 400000)[0]
        self.assertAlmostEqual(model.predict_listing(duplex)[0], 2 * unit, places=4)


class TestImplausiblyCheap(unittest.TestCase):
    def homes(self):
        base = [{"property_id": str(i), "price": 340000.0, "sqft": 2000.0, "zip": "75001"} for i in range(8)]       # $170/sqft
        return base + [{"property_id": "typo", "price": 1850.0, "sqft": 1811.0, "zip": "75001"},
                       {"property_id": "cheap", "price": 80000.0, "sqft": 1216.0, "zip": "75001"},                  # $66/sqft
                       {"property_id": "ok_low", "price": 250000.0, "sqft": 1900.0, "zip": "75001"}]                # $132/sqft: a real bargain

    def test_price_errors_and_placeholder_prices_are_flagged_but_real_bargains_are_not(self):
        from src.candidates import implausibly_cheap
        self.assertEqual(implausibly_cheap(self.homes()), {"typo", "cheap"})

    def test_a_zip_with_few_homes_uses_the_overall_median(self):
        from src.candidates import implausibly_cheap
        homes = self.homes() + [{"property_id": "lone", "price": 90000.0, "sqft": 1500.0, "zip": "99999"}]
        self.assertIn("lone", implausibly_cheap(homes))

    def test_screen_rejects_flagged_ids_and_no_showings_listings(self):
        from src.candidates import screen_listing
        listing = {"property_id": "typo", "price": 1850, "sqft": 1811, "beds": 4, "year_built": 2020, "city": "Princeton",
                   "property_type": "single_family", "description": "Nice."}
        kwargs = dict(max_price=500000, min_year_built=2011, exclude_patterns=["no showings"], allowed_cities=None)
        self.assertEqual(screen_listing(listing, cheap_ids={"typo"}, **kwargs), "implausibly_cheap")
        occupied = {**listing, "property_id": "x", "price": 300000, "description": "The property is occupied. There will be no showings or inspections."}
        self.assertEqual(screen_listing(occupied, **kwargs), "pattern:no showings")

    def test_empty_input_is_fine(self):
        from src.candidates import implausibly_cheap
        self.assertEqual(implausibly_cheap([]), set())


class TestForeclosureScreen(unittest.TestCase):
    LISTING = {"property_id": "f", "price": 366000, "sqft": 4226, "beds": 5, "year_built": 2023, "city": "Forney",
               "property_type": "single_family", "description": "Won't last long.", "is_foreclosure": True}
    KWARGS = dict(max_price=500000, min_year_built=2011, exclude_patterns=[], allowed_cities=None)

    def test_foreclosures_are_excluded_by_default_in_the_pipeline_setting(self):
        from src.candidates import screen_listing
        self.assertEqual(screen_listing(self.LISTING, exclude_foreclosures=True, **self.KWARGS), "foreclosure")

    def test_they_can_be_allowed_and_ordinary_listings_are_untouched(self):
        from src.candidates import screen_listing
        self.assertIsNone(screen_listing(self.LISTING, exclude_foreclosures=False, **self.KWARGS))
        self.assertIsNone(screen_listing({**self.LISTING, "is_foreclosure": False}, exclude_foreclosures=True, **self.KWARGS))

    def test_the_api_flag_is_parsed(self):
        from src.candidates import parse_sale_listing
        self.assertTrue(parse_sale_listing({"flags": {"is_foreclosure": True}, "address": {}})["is_foreclosure"])
        self.assertFalse(parse_sale_listing({"flags": {}, "address": {}})["is_foreclosure"])
        self.assertFalse(parse_sale_listing({"address": {}})["is_foreclosure"])
