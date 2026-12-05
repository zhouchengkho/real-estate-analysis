"""A static PNG map with numbered pins, built from OpenStreetMap tiles in pure Python (no Pillow), so it can sit inline in an email.

Tiles come from tile.openstreetmap.org and are cached in cache/tiles/ (a run needs about 6-12 of them; the OSM tile policy allows this light,
cached use with an identifying User-Agent). Map data (c) OpenStreetMap contributors: show that credit next to the image.
"""
import math
import struct
import zlib
from pathlib import Path

import requests

TILE = 256
TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
USER_AGENT = "real-estate-deal-screen/1.0 (personal research)"
CREDIT = "Map data © OpenStreetMap contributors"
# 3x5 bitmap glyphs, 15 bits each, row by row. Uppercase only: labels are upper-cased.
FONT = dict(zip("0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ:-. ", """
111101101101111 010110010010111 111001111100111 111001111001111 101101111001001 111100111001111 111100111101111 111001001001001
111101111101111 111101111001111 010101111101101 110101110101110 011100100100011 110101101101110 111100110100111 111100110100100
011100101101011 101101111101101 111010010010111 001001001101010 101101110101101 100100100100111 101111111101101 110101101101101
010101101101010 110101110100100 010101101110011 110101110101101 011100010001110 111010010010010 101101101101111 101101101101010
101101111111101 101101010101101 101101010010010 111001010100111 000010000010000 000000111000000 000000000000010 000000000000000""".split()))


def world_px(lat, lon, zoom):
    """Web Mercator pixel position of a point at `zoom`."""
    scale = TILE * 2 ** zoom
    s = math.sin(math.radians(lat))
    return (lon + 180) / 360 * scale, (0.5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)) * scale


def decode_png(data):
    """(width, height, RGB bytearray) for an 8-bit palette, RGB or RGBA PNG, the formats map tiles use."""
    pos, chunks, idat = 8, {}, bytearray()
    while pos < len(data):
        length, kind = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + length]
        if kind == b"IDAT":
            idat += body
        else:
            chunks[kind] = body
        pos += 12 + length
    w, h, depth, color = struct.unpack(">IIBB", chunks[b"IHDR"][:10])
    bpp = {3: 1, 2: 3, 6: 4}.get(color)
    if depth != 8 or bpp is None or chunks[b"IHDR"][12]:
        raise ValueError(f"unsupported PNG (depth {depth}, color type {color}, or interlaced)")
    raw, stride = zlib.decompress(bytes(idat)), w * bpp
    pixels, prev = bytearray(h * stride), bytearray(stride)
    for y in range(h):
        kind, line = raw[y * (stride + 1)], bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        for x in range(stride) if kind else ():
            left = line[x - bpp] if x >= bpp else 0
            if kind == 1:
                line[x] = (line[x] + left) & 255
            elif kind == 2:
                line[x] = (line[x] + prev[x]) & 255
            elif kind == 3:
                line[x] = (line[x] + (left + prev[x]) // 2) & 255
            else:
                up_left = prev[x - bpp] if x >= bpp else 0
                p = left + prev[x] - up_left
                pa, pb, pc = abs(p - left), abs(p - prev[x]), abs(p - up_left)
                line[x] = (line[x] + (left if pa <= pb and pa <= pc else prev[x] if pb <= pc else up_left)) & 255
        pixels[y * stride:(y + 1) * stride] = prev = line
    if bpp == 3:
        return w, h, pixels
    rgb = bytearray(w * h * 3)
    if bpp == 4:
        for ch in range(3):
            rgb[ch::3] = pixels[ch::4]
    else:
        palette = chunks[b"PLTE"]
        for ch in range(3):
            rgb[ch::3] = pixels.translate(bytes(palette[i * 3 + ch] if i * 3 + ch < len(palette) else 0 for i in range(256)))
    return w, h, rgb


def encode_png(w, h, rgb):
    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    rows = b"".join(b"\x00" + bytes(rgb[y * w * 3:(y + 1) * w * 3]) for y in range(h))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b"")


def fetch_tile(z, x, y, cache_dir):
    path = Path(cache_dir) / str(z) / str(x) / f"{y}.png"
    if not path.exists():
        resp = requests.get(TILE_URL.format(z=z, x=x, y=y), headers={"User-Agent": USER_AGENT}, timeout=30)
        resp.raise_for_status()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(resp.content)
    return path.read_bytes()


def _set(canvas, w, h, x, y, color):
    if 0 <= x < w and 0 <= y < h:
        canvas[(y * w + x) * 3:(y * w + x) * 3 + 3] = bytes(color)


def draw_dot(canvas, w, h, cx, cy, color, radius=6):
    """A filled circle with a white rim marking a home."""
    for dy in range(-radius - 2, radius + 3):
        for dx in range(-radius - 2, radius + 3):
            d = dx * dx + dy * dy
            if d <= (radius + 2) ** 2:
                _set(canvas, w, h, cx + dx, cy + dy, color if d <= radius ** 2 else (255, 255, 255))


SCALE, ADVANCE, BOX_H = 2, 8, 18  # glyphs drawn at 2x: 6x10 pixels, 8 apart, in an 18-pixel-tall box


def label_width(text):
    return len(text) * ADVANCE + 6


def draw_label(canvas, w, h, left, top, text, color):
    """White upper-case text on a box of `color` with a white rim; `left, top` is the box's corner."""
    bw = label_width(text)
    for y in range(top, top + BOX_H):
        for x in range(left, left + bw):
            edge = y in (top, top + BOX_H - 1) or x in (left, left + bw - 1)
            _set(canvas, w, h, x, y, (255, 255, 255) if edge else color)
    for n, ch in enumerate(text.upper()):
        for bit, on in enumerate(FONT.get(ch, FONT[" "])):
            if on == "1":
                for sx in range(SCALE):
                    for sy in range(SCALE):
                        _set(canvas, w, h, left + 4 + n * ADVANCE + bit % 3 * SCALE + sx, top + 4 + bit // 3 * SCALE + sy, (255, 255, 255))


def place_labels(points, texts):
    """Top-left corner for each label: beside its dot (right, left, above, below, then diagonally further out), taking the first spot that
    avoids the labels and dots already placed, else the spot with the least overlap. Earlier labels win, so top-ranked homes stay clearest."""
    taken = [(x - 8, y - 8, x + 8, y + 8) for x, y in points]
    corners = []

    def overlap(b):
        return sum(max(0, min(b[2], t[2]) - max(b[0], t[0])) * max(0, min(b[3], t[3]) - max(b[1], t[1])) for t in taken)

    for (x, y), text in zip(points, texts):
        bw = label_width(text)
        mid = y - BOX_H // 2
        options = [(x + 10, mid), (x - 10 - bw, mid), (x - bw // 2, y - 10 - BOX_H), (x - bw // 2, y + 10)]
        options += [(ox, oy + d) for d in (-BOX_H - 2, BOX_H + 2, -2 * BOX_H - 4, 2 * BOX_H + 4) for ox, oy in options[:2]]
        boxes = [(ox, oy, ox + bw, oy + BOX_H) for ox, oy in options]
        best = min(boxes, key=lambda b: (overlap(b) > 0, overlap(b)))  # first clear spot (min is stable), else least overlap
        taken.append(best)
        corners.append(best[:2])
    return corners


def render_map(pins, cache_dir, max_size=640, pad=70, max_zoom=15):
    """PNG bytes of a map framing `pins` [(lat, lon, label text, (r, g, b))], at the deepest zoom where they fit in `max_size` pixels.
    Each home gets a dot and a label box such as "1: REALTY"."""
    zoom = max_zoom
    while zoom > 1:
        xs, ys = zip(*(world_px(lat, lon, zoom) for lat, lon, _, _ in pins))
        if max(xs) - min(xs) <= max_size - 2 * pad and max(ys) - min(ys) <= max_size - 2 * pad:
            break
        zoom -= 1
    w = max(int(max(xs) - min(xs)) + 2 * pad, max_size)
    h = max(int(max(ys) - min(ys)) + 2 * pad, max_size // 2)
    x0, y0 = (max(xs) + min(xs)) / 2 - w / 2, (max(ys) + min(ys)) / 2 - h / 2
    canvas = bytearray(w * h * 3)
    for tx in range(int(x0 // TILE), int((x0 + w) // TILE) + 1):
        for ty in range(int(y0 // TILE), int((y0 + h) // TILE) + 1):
            tw, th, tile = decode_png(fetch_tile(zoom, tx, ty, cache_dir))
            ox, oy = int(tx * TILE - x0), int(ty * TILE - y0)  # tile's top-left on the canvas
            cols = range(max(0, -ox), min(tw, w - ox))
            if not cols:
                continue
            for row in range(max(0, -oy), min(th, h - oy)):
                dst = ((oy + row) * w + ox + cols.start) * 3
                canvas[dst:dst + len(cols) * 3] = tile[(row * tw + cols.start) * 3:(row * tw + cols.stop) * 3]
    points = [(int(world_px(lat, lon, zoom)[0] - x0), int(world_px(lat, lon, zoom)[1] - y0)) for lat, lon, _, _ in pins]
    for (x, y), (_, _, _, color) in zip(points, pins):
        draw_dot(canvas, w, h, x, y, color)
    corners = place_labels(points, [p[2] for p in pins])
    for (left, top), (_, _, text, color) in reversed(list(zip(corners, pins))):
        draw_label(canvas, w, h, left, top, text, color)
    return encode_png(w, h, canvas)
