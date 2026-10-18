import sys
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
        self.assertEqual(extract_detail_facts({"detail": {}}), {"hoa_monthly": None, "tax_rate_pct": None})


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
