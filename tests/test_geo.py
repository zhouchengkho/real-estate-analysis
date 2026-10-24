import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.geo import key, lookup_places, parse_geographies

GEOGRAPHIES = {
    "Incorporated Places": [{"NAME": "Princeton city"}],
    "Unified School Districts": [{"NAME": "McKinney Independent School District"}],
    "Counties": [{"NAME": "Collin County"}],
    "Census Tracts": [{"GEOID": "48085030201", "NAME": "Census Tract 302.01"}],
}


class TestParse(unittest.TestCase):
    def test_extracts_city_district_county_and_tract(self):
        self.assertEqual(parse_geographies(GEOGRAPHIES), {"place": "Princeton", "isd": "McKinney Independent School District",
                                                          "county": "Collin County", "tract": "48085030201"})

    def test_unincorporated_address_has_no_place(self):
        parsed = parse_geographies({**GEOGRAPHIES, "Incorporated Places": []})
        self.assertIsNone(parsed["place"])
        self.assertEqual(parsed["isd"], "McKinney Independent School District")

    def test_town_suffix_is_stripped_too_and_missing_layers_are_tolerated(self):
        self.assertEqual(parse_geographies({"Incorporated Places": [{"NAME": "Weston town"}]})["place"], "Weston")
        self.assertEqual(parse_geographies({}), {"place": None, "isd": None, "county": None, "tract": None})


class TestCache(unittest.TestCase):
    def test_each_coordinate_is_fetched_once_and_failures_are_not_cached(self):
        path = Path(tempfile.mkdtemp()) / "geo.json"
        calls = []

        def fetch(point):
            calls.append(point)
            return None if point == (33.3, -96.8) else {"place": "X", "isd": "Y", "county": "Z", "tract": "T"}

        table = lookup_places([(33.1, -96.7), (33.3, -96.8), (33.1, -96.7)], path, workers=1, fetch=fetch)
        self.assertEqual(sorted(calls), [(33.1, -96.7), (33.3, -96.8)])
        self.assertIn(key(33.1, -96.7), table)
        self.assertNotIn(key(33.3, -96.8), table)
        calls.clear()
        lookup_places([(33.1, -96.7), (33.3, -96.8)], path, workers=1, fetch=fetch)
        self.assertEqual(calls, [(33.3, -96.8)])
        self.assertEqual(set(json.loads(path.read_text())), {key(33.1, -96.7)})


if __name__ == "__main__":
    unittest.main()
