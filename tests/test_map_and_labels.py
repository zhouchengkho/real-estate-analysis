import struct
import sys
import unittest
import zlib
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.candidates import type_label
from src.emailer import send_email
from src.location import location_features
from src.report import PIN_BLUE, map_html, map_pins
from src import staticmap


def png(w, h, color_type, rows, palette=None):
    """A PNG from already-filtered rows (each a filter byte plus data), so the decoder's unfiltering is what gets tested."""
    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, color_type, 0, 0, 0))
            + (chunk(b"PLTE", palette) if palette else b"") + chunk(b"IDAT", zlib.compress(b"".join(rows))) + chunk(b"IEND", b""))


class TestTypeLabel(unittest.TestCase):
    def test_labels(self):
        self.assertEqual(type_label({"property_type": "single_family", "units": 1}), "Single family")
        self.assertEqual(type_label({"property_type": "multi_family", "units": 2}), "Duplex")
        self.assertEqual(type_label({"property_type": "multi_family", "units": 3}), "Triplex")
        self.assertEqual(type_label({"property_type": "multi_family", "description": "Brick fourplex"}), "Fourplex")
        self.assertEqual(type_label({"property_type": "multi_family", "description": "investment"}), "Multi-family")
        self.assertEqual(type_label({"property_type": "townhomes"}), "Townhouse")


class TestLocationFeatures(unittest.TestCase):
    POI = {"bbox": "40.3,-80.2,40.6,-79.8", "hospitals": [[40.45, -80.0]], "supermarkets": [[40.45, -80.0]], "freeway": [[40.45, -80.0]],
           "junctions": [[40.45, -80.0]], "centers": [[40.45, -80.0]]}

    def test_home_outside_the_data_gets_no_distances(self):
        self.assertIsNone(location_features(32.9, -96.8, self.POI))  # a Dallas file used for Pittsburgh gave 1,000-mile distances

    def test_home_inside_gets_short_distances(self):
        self.assertLess(location_features(40.46, -80.0, self.POI)["supermarket_mi"], 1)


class TestPng(unittest.TestCase):
    def test_round_trip(self):
        rgb = bytearray(range(2 * 2 * 3))
        self.assertEqual(staticmap.decode_png(staticmap.encode_png(2, 2, rgb)), (2, 2, rgb))

    def test_palette_and_every_filter(self):
        # 3x1 palette rows of indexes [1, 2, 3]; each row encoded with one filter type against the identical row above.
        line = bytes([1, 2, 3])
        rows = [b"\x00" + line, b"\x01" + bytes([1, 1, 1]), b"\x02" + bytes(3), b"\x03" + bytes([1, 2 - 1, 3 - 2]), b"\x04" + bytes([0, 0, 0])]
        palette = bytes([0, 0, 0, 10, 20, 30, 40, 50, 60, 70, 80, 90])
        w, h, rgb = staticmap.decode_png(png(3, 5, 3, rows, palette))
        self.assertEqual(rgb, bytearray(bytes([10, 20, 30, 40, 50, 60, 70, 80, 90]) * 5))

    def test_pins_are_drawn_where_the_homes_are(self):
        tile = staticmap.encode_png(256, 256, bytearray(b"\xee" * 256 * 256 * 3))
        with mock.patch.object(staticmap, "fetch_tile", return_value=tile):
            out = staticmap.render_map([(40.45, -80.0, "1: REALTY", (1, 2, 3)), (40.47, -79.95, "2: FLEMING", (1, 2, 3))], "unused")
        w, h, rgb = staticmap.decode_png(out)
        self.assertIn(bytes([1, 2, 3]), bytes(rgb))
        self.assertIn(b"\xee\xee\xee", bytes(rgb))


class TestMapInEmail(unittest.TestCase):
    def test_short_street_names(self):
        from src.report import short_street
        self.assertEqual(short_street("1839 Realty Ave"), "Realty")
        self.assertEqual(short_street("3626-3628 Perrysville Ave"), "Perrysville")
        self.assertEqual(short_street("16 E Meyers St"), "Meyers")
        self.assertEqual(short_street("9238 Bissell Way"), "Bissell")

    def test_labels_avoid_each_other(self):
        corners = staticmap.place_labels([(100, 100), (104, 100)], ["1: ABC", "2: DEF"])
        self.assertNotEqual(corners[0], corners[1])

    def test_pins_follow_card_numbers_then_requested(self):
        a, b, r = ({"property_id": p, "lat": 40.4, "lon": -80, "address": p, "city": "X", "property_type": "single_family"} for p in "abr")
        pins = map_pins([a, b], [r, a])
        self.assertEqual([(n, c["property_id"], req) for n, c, req in pins], [(1, "a", False), (2, "b", False), (3, "r", True)])
        self.assertIn("(requested)", map_html(pins, "cid:map.png"))
        self.assertIn("#%02x%02x%02x" % PIN_BLUE, map_html(pins, "cid:map.png"))

    def test_smtp_sends_the_map_inline_and_files_as_attachments(self):
        env = {"SMTP_HOST": "h", "SMTP_USER": "u", "EMAIL_TO": "me@example.com"}
        with mock.patch("src.emailer.smtplib.SMTP") as smtp:
            send_email("s", "t", '<img src="cid:map.png">', env=env, attachments=[("t.html", b"<p>", "html"), ("map.png", b"PNG", "png")])
        sent = smtp.return_value.send_message.call_args.args[0]
        self.assertEqual([p.get_filename() for p in sent.iter_attachments()], ["t.html"])
        images = [p for p in sent.walk() if p.get_content_type() == "image/png"]
        self.assertEqual(images[0]["Content-ID"], "<map.png>")

    def test_resend_marks_the_map_inline(self):
        with mock.patch("src.emailer.requests.post") as post:
            post.return_value.status_code = 200
            send_email("s", "t", "h", env={"RESEND_API_KEY": "k", "EMAIL_TO": "m@x.com"}, attachments=[("map.png", b"PNG", "png")])
        self.assertEqual(post.call_args.kwargs["json"]["attachments"][0]["content_id"], "map.png")


if __name__ == "__main__":
    unittest.main()
