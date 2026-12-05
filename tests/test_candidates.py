import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.candidates import filter_candidates, parse_listing, rank_by_price_per_sqft

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "sample_search_response.json"


class TestParseListing(unittest.TestCase):
    def test_parses_real_sample_response(self):
        data = json.loads(FIXTURE_PATH.read_text())
        parsed = [parse_listing(r) for r in data["searchResults"]]
        self.assertEqual(len(parsed), 5)
        first = parsed[0]
        self.assertEqual(first["address"], "8521 Torreon St")
        self.assertEqual(first["price"], 99900.0)
        self.assertEqual(first["year_built"], 2020)

    def test_missing_sqft_yields_no_price_per_sqft(self):
        parsed = parse_listing(
            {"homeData": {"priceInfo": {"amount": "100000"}, "sqftInfo": {}, "propertyType": 8}}
        )
        self.assertIsNone(parsed["price_per_sqft"])

    def test_price_per_sqft_computed_when_both_present(self):
        parsed = parse_listing(
            {"homeData": {"priceInfo": {"amount": "200000"}, "sqftInfo": {"amount": "2000"}, "propertyType": 6}}
        )
        self.assertEqual(parsed["price_per_sqft"], 100.0)
        self.assertEqual(parsed["property_type"], "Single Family Residential")


class TestFilterCandidates(unittest.TestCase):
    def setUp(self):
        data = json.loads(FIXTURE_PATH.read_text())
        self.parsed = [parse_listing(r) for r in data["searchResults"]]

    def test_excludes_listings_without_sqft(self):
        filtered = filter_candidates(self.parsed)
        self.assertTrue(all(listing["price_per_sqft"] is not None for listing in filtered))
        # 3 of the 5 fixture listings lack sqft (vacant land / no data)
        self.assertEqual(len(filtered), 2)

    def test_excludes_vacant_land(self):
        filtered = filter_candidates(self.parsed)
        self.assertTrue(all(listing["property_type"] != "Vacant Land" for listing in filtered))

    def test_max_price_filter(self):
        filtered = filter_candidates(self.parsed, max_price=80000)
        self.assertTrue(all(listing["price"] <= 80000 for listing in filtered))

    def test_min_year_built_filter(self):
        filtered = filter_candidates(self.parsed, min_year_built=2020)
        self.assertTrue(all(listing["year_built"] >= 2020 for listing in filtered))


class TestRankByPricePerSqft(unittest.TestCase):
    def test_sorts_ascending_by_default(self):
        listings = [
            {"price_per_sqft": 150},
            {"price_per_sqft": 90},
            {"price_per_sqft": 200},
        ]
        ranked = rank_by_price_per_sqft(listings)
        self.assertEqual([l["price_per_sqft"] for l in ranked], [90, 150, 200])

    def test_truncates_to_top_n(self):
        listings = [{"price_per_sqft": i} for i in range(10)]
        ranked = rank_by_price_per_sqft(listings, top_n=3)
        self.assertEqual(len(ranked), 3)
        self.assertEqual([l["price_per_sqft"] for l in ranked], [0, 1, 2])

    def test_descending_order(self):
        listings = [{"price_per_sqft": 1}, {"price_per_sqft": 3}, {"price_per_sqft": 2}]
        ranked = rank_by_price_per_sqft(listings, descending=True)
        self.assertEqual([l["price_per_sqft"] for l in ranked], [3, 2, 1])


if __name__ == "__main__":
    unittest.main()


class TestRentModelInputAndFlags(unittest.TestCase):
    def test_estimate_trusted_only_for_resale_homes_near_list_price(self):
        from src.candidates import rent_model_input
        base = {"price": 300000, "is_new_construction": False}
        self.assertEqual(rent_model_input({**base, "realtor_estimate": 310000})[1], "estimate")
        self.assertEqual(rent_model_input({**base, "realtor_estimate": 430000})[1], "list price")
        self.assertEqual(rent_model_input({**base, "realtor_estimate": 200000})[1], "list price")
        self.assertEqual(rent_model_input({**base, "realtor_estimate": None})[0]["realtor_estimate"], 300000)
        self.assertEqual(rent_model_input({**base, "realtor_estimate": 310000, "is_new_construction": True})[1], "list price")

    def test_reo_and_incentive_wording(self):
        from src.candidates import description_flags
        self.assertTrue(description_flags("Offered by the Secretary of Veterans Affairs, vrmproperties.com")["reo_or_as_is"])
        self.assertFalse(description_flags("Beautiful home with updated kitchen")["reo_or_as_is"])
        self.assertFalse(description_flags("Seller pays no closing costs; buyer pays survey")["incentives_mentioned"])
        self.assertTrue(description_flags("Seller will help with closing costs")["incentives_mentioned"])

    def test_history_facts_find_first_listing_and_peak_price(self):
        import datetime
        from src.candidates import history_facts
        recent = lambda d: (datetime.date.today() - datetime.timedelta(days=d)).isoformat()
        detail = {"property_history": [{"date": recent(300), "event_name": "Listed", "price": 339500}, {"date": recent(250), "event_name": "Price Changed", "price": 294500},
                                        {"date": recent(20), "event_name": "Listed", "price": 254500}, {"date": recent(2000), "event_name": "Listed", "price": 500000}],
                  "tax_history": [{"year": 2025, "tax": 1, "assessment": {"total": 374000}}]}
        facts = history_facts(detail)
        self.assertEqual((facts["first_listed"], facts["peak_price"], facts["assessed_value"]), (recent(300), 339500, 374000))


class TestAllowedTypes(unittest.TestCase):
    def test_townhomes_are_screened_out_unless_allowed(self):
        from src.candidates import screen_listing
        home = {"price": 300000, "sqft": 1800, "beds": 3, "year_built": 2020, "property_type": "townhomes", "description": "", "city": "Plano"}
        kwargs = dict(max_price=500000, min_year_built=2011, exclude_patterns=[])
        self.assertEqual(screen_listing(home, **kwargs), "type_townhomes")
        self.assertIsNone(screen_listing(home, allowed_types=("townhomes",), **kwargs))


class TestImputeDuplexSqft(unittest.TestCase):
    def test_duplex_without_size_gets_the_typical_size_for_its_bedrooms(self):
        from src.candidates import impute_duplex_sqft
        sized = [{"property_type": "multi_family", "sqft": 1800.0, "beds": 4.0, "description": "duplex"} for _ in range(5)]
        target = {"property_type": "multi_family", "sqft": None, "beds": 6.0, "description": "full duplex"}
        impute_duplex_sqft(sized + [target])
        self.assertEqual(target["sqft"], 2700)  # 450 sqft per bedroom x 6
        self.assertTrue(target["sqft_imputed"])

    def test_only_duplexes_missing_size_are_touched(self):
        from src.candidates import impute_duplex_sqft
        house = {"property_type": "single_family", "sqft": None, "beds": 3.0, "description": "house"}
        fourplex = {"property_type": "multi_family", "sqft": None, "beds": 8.0, "description": "fourplex"}
        impute_duplex_sqft([house, fourplex])
        self.assertIsNone(house["sqft"])
        self.assertIsNone(fourplex["sqft"])


class TestImputeIgnoresTownhomes(unittest.TestCase):
    def test_only_duplexes_set_the_size_per_bedroom(self):
        from src.candidates import impute_duplex_sqft
        townhomes = [{"property_type": "multi_family", "sqft": 1500.0, "beds": 2.0, "description": "new townhome"} for _ in range(8)]  # 750 per bed
        target = {"property_type": "multi_family", "sqft": None, "beds": 6.0, "description": "full duplex"}
        impute_duplex_sqft(townhomes + [target])
        self.assertEqual(target["sqft"], 2736)  # the 456 default x 6, untouched by the townhomes
