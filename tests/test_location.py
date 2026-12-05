import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.location import count_within, location_features, miles_between, nearest_miles, quartile_span


class TestLocation(unittest.TestCase):
    def test_one_degree_of_latitude_is_about_69_miles(self):
        self.assertAlmostEqual(miles_between(33.0, -96.7, 34.0, -96.7), 69.0, delta=0.1)

    def test_longitude_degrees_shrink_with_latitude(self):
        self.assertAlmostEqual(miles_between(33.0, -96.0, 33.0, -97.0), 69.0 * 0.8387, delta=0.3)

    def test_nearest_and_count_within(self):
        points = [[33.0, -96.7], [33.05, -96.7], [33.5, -96.7]]
        self.assertAlmostEqual(nearest_miles(points, 33.001, -96.7), 0.069, delta=0.01)
        self.assertEqual(count_within(points, 33.0, -96.7, 4.0), 2)

    def test_features_use_each_point_set(self):
        poi = {"hospitals": [[33.0, -96.7]], "supermarkets": [[33.0, -96.7], [33.02, -96.7]], "freeway": [[33.1, -96.7]],
               "junctions": [[33.2, -96.7]], "centers": [[33.0, -96.8]]}
        f = location_features(33.0, -96.7, poi)
        self.assertEqual(f["hospital_mi"], 0)
        self.assertEqual(f["supermarkets_2mi"], 2)
        self.assertAlmostEqual(f["freeway_mi"], 6.9, delta=0.1)
        self.assertGreater(f["center_mi"], 5)

    def test_quartile_span(self):
        low, high = quartile_span(list(range(1, 101)))
        self.assertLess(low, high)


if __name__ == "__main__":
    unittest.main()


class TestSchoolProfile(unittest.TestCase):
    def school(self, level, rating, miles, funding="public", district="X ISD"):
        return {"funding_type": funding, "rating": rating, "distance_in_miles": miles, "education_levels": [level], "district": district}

    def test_uses_nearest_rated_public_school_per_level_and_weights_them(self):
        from src.location import school_profile
        detail = {"schools": [
            self.school("elementary", 4, 1.2), self.school("elementary", 8, 1.3), self.school("middle", 6, 0.8), self.school("high", 4, 2.2),
            self.school("elementary", 10, 0.5, funding="private"), self.school("high", None, 0.1)]}
        profile = school_profile(detail)
        self.assertEqual((profile["elementary"], profile["middle"], profile["high"]), (4, 6, 4))
        self.assertAlmostEqual(profile["score"], 0.4 * 4 + 0.3 * 6 + 0.3 * 4)
        self.assertEqual(profile["district"], "X ISD")

    def test_missing_levels_are_renormalised_and_empty_gives_none(self):
        from src.location import school_profile
        self.assertAlmostEqual(school_profile({"schools": [self.school("elementary", 8, 1.0)]})["score"], 8.0)
        self.assertIsNone(school_profile({"schools": []})["score"])


class TestGreedyClusters(unittest.TestCase):
    def test_nearby_points_share_a_cluster_led_by_the_highest_priority(self):
        from src.location import greedy_clusters
        pts = [{"id": "a", "lat": 33.0, "lon": -96.7}, {"id": "b", "lat": 33.002, "lon": -96.7}, {"id": "c", "lat": 33.5, "lon": -96.7},
               {"id": "d", "lat": 33.001, "lon": -96.701}]
        clusters = greedy_clusters(pts, 0.5)
        self.assertEqual(len(clusters), 2)
        self.assertEqual(clusters[0][0]["id"], "a")
        self.assertEqual(sorted(p["id"] for p in clusters[0][1]), ["a", "b", "d"])
        self.assertEqual(clusters[1][0]["id"], "c")

    def test_every_point_lands_in_exactly_one_cluster(self):
        from src.location import greedy_clusters
        pts = [{"id": i, "lat": 33.0 + i * 0.01, "lon": -96.7} for i in range(20)]
        members = [p["id"] for _, group in greedy_clusters(pts, 0.5) for p in group]
        self.assertEqual(sorted(members), list(range(20)))


class TestLocationBlurb(unittest.TestCase):
    def test_blurb_includes_district_schools_distances_flood_and_zip(self):
        from src.location import location_blurb
        c = {"schools": {"district": "Denton Independent School District", "elementary": 4, "middle": 6, "high": 4},
             "distances": {"supermarket_mi": 1.14, "hospital_mi": 4.8, "ramp_mi": 2.26}, "flood_zone": "X (unshaded)",
             "zip_rent_premium_pct": 8.2, "zip": "75078"}
        text = location_blurb(c)
        for piece in ("Denton ISD, nearest rated schools 4/6/4", "1.1 mi to a supermarket", "4.8 to a hospital", "2.3 to a freeway ramp",
                      "FEMA flood zone X", "75078 rents run +8% versus the market average"):
            self.assertIn(piece, text)

    def test_missing_pieces_are_skipped_and_small_zip_premium_is_not_mentioned(self):
        from src.location import location_blurb
        self.assertEqual(location_blurb({}), "")
        self.assertNotIn("rents run", location_blurb({"zip_rent_premium_pct": 1.5, "flood_zone": "X"}))
        self.assertIn("schools -/6/-", location_blurb({"schools": {"district": "X Independent School District", "middle": 6}}))

    def test_mckinney_district_keeps_its_capital_k(self):
        from src.location import location_blurb
        self.assertIn("McKinney ISD", location_blurb({"schools": {"district": "Mckinney Independent School District", "elementary": 1}}))

    def test_extract_location_facts(self):
        from src.location import extract_location_facts
        detail = {"detail": {"schools": [{"funding_type": "public", "rating": 7, "distance_in_miles": 1.0, "education_levels": ["elementary"], "district": "A ISD"}],
                             "local": {"flood": {"fema_zone": ["X (unshaded)"], "flood_factor_score": 1}}}}
        facts = extract_location_facts(detail)
        self.assertEqual((facts["schools"]["elementary"], facts["flood_zone"], facts["flood_factor"]), (7, "X (unshaded)", 1))
        self.assertEqual(extract_location_facts({"detail": {}})["flood_zone"], None)
