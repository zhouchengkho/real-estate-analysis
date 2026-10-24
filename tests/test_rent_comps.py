import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.candidates import parse_rent_comp

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "sample_realtor_rent_response.json"


class TestParseRentComp(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(FIXTURE_PATH.read_text())

    def test_parses_real_sample_response(self):
        parsed = [parse_rent_comp(r) for r in self.data["searchResults"]]
        self.assertEqual(len(parsed), 5)
        self.assertTrue(all(p["price_per_sqft"] is not None for p in parsed))

    def test_uses_midpoint_of_range_when_singular_price_is_null(self):
        parsed = parse_rent_comp(
            {"list_price": None, "list_price_min": 700, "list_price_max": 1100, "sqft": None,
             "sqft_min": 400, "sqft_max": 1000, "address": {}}
        )
        self.assertEqual(parsed["price"], 900.0)
        self.assertEqual(parsed["sqft"], 700.0)

    def test_prefers_singular_price_when_present(self):
        parsed = parse_rent_comp(
            {"list_price": 2000, "list_price_min": 1800, "list_price_max": 2200,
             "sqft": 1500, "sqft_min": 1400, "sqft_max": 1600, "address": {}}
        )
        self.assertEqual(parsed["price"], 2000.0)
        self.assertEqual(parsed["sqft"], 1500.0)

    def test_county_is_carried_through(self):
        parsed = [parse_rent_comp(r) for r in self.data["searchResults"]]
        self.assertTrue(all(p["county"] == "Dallas" for p in parsed))


if __name__ == "__main__":
    unittest.main()


class TestRentCompBaths(unittest.TestCase):
    def test_baths_come_through_as_a_number_or_a_range_midpoint(self):
        self.assertEqual(parse_rent_comp({"baths": "2.5", "address": {}})["baths"], 2.5)
        self.assertEqual(parse_rent_comp({"baths": None, "baths_min": 1, "baths_max": 2, "address": {}})["baths"], 1.5)
        self.assertIsNone(parse_rent_comp({"address": {}})["baths"])
