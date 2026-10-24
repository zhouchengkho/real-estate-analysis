import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.pipeline import LOCAL_LABEL, Caller


class Budget:
    def consume(self, n):
        pass

    def reconcile(self, info):
        pass


class TestFreshLabelsAndLocalLabels(unittest.TestCase):
    def make(self):
        d = Path(tempfile.mkdtemp())
        return d, Caller(Budget(), d, False, {"rent": 30, "sale": 1})

    def test_only_unexpired_entries_with_the_prefix_are_listed(self):
        d, caller = self.make()
        (d / "rentlocal_33.2000_-96.7000_1.5.json").write_text("{}")
        (d / "rentlocal_33.3000_-96.8000_1.5.json").write_text("{}")
        (d / "sale_x.json").write_text("{}")
        old = time.time() - 40 * 86400
        os.utime(d / "rentlocal_33.3000_-96.8000_1.5.json", (old, old))
        self.assertEqual(caller.fresh_labels("rentlocal_", "rent"), ["rentlocal_33.2000_-96.7000_1.5"])

    def test_read_returns_the_stored_response(self):
        d, caller = self.make()
        (d / "rentlocal_1.0000_2.0000_1.5.json").write_text(json.dumps({"searchResults": [1]}))
        self.assertEqual(caller.read("rentlocal_1.0000_2.0000_1.5"), {"searchResults": [1]})

    def test_center_coordinates_are_parsed_from_the_label(self):
        m = LOCAL_LABEL.match("rentlocal_33.2178_-96.5183_1.5")
        self.assertEqual((float(m.group(1)), float(m.group(2))), (33.2178, -96.5183))
        self.assertIsNone(LOCAL_LABEL.match("rent_y2011_celina_tx"))


if __name__ == "__main__":
    unittest.main()
