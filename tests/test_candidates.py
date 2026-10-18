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
