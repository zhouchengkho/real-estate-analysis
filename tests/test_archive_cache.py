import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from archive_cache import scrub


class TestScrub(unittest.TestCase):
    def test_removes_google_key_and_signature_but_keeps_the_rest_of_the_url(self):
        url = "https://maps.googleapis.com/maps/api/streetview?channel=rdc&key=AIzaSyABC_def-123&location=1%20Main&signature=Ab-c_d%3D"
        out = scrub(url)
        self.assertNotIn("AIza", out)
        self.assertNotIn("Ab-c_d", out)
        self.assertIn("location=1%20Main", out)


if __name__ == "__main__":
    unittest.main()
