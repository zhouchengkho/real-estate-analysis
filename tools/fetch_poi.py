"""Fetch hospitals, supermarkets, freeways, freeway ramps and town centers around the corridor from OpenStreetMap (free, no key).

Writes cache/osm_poi.json. OpenStreetMap data is (c) OpenStreetMap contributors, ODbL. The public Overpass server is busy and
flaky, so each query retries with backoff. These features change slowly: refetch only every few months.

Run: python3 -I tools/fetch_poi.py
"""
import glob
import json
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "cache" / "osm_poi.json"
SERVERS = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter"]


def corridor_bbox(pad=0.06):
    lats, lons = [], []
    for path in glob.glob(str(ROOT / "cache" / "sale_*.json")):
        for r in json.load(open(path)).get("searchResults", []):
            a = r.get("address") or {}
            if a.get("latitude"):
                lats.append(a["latitude"])
                lons.append(a["longitude"])
    return f"{min(lats) - pad},{min(lons) - pad},{max(lats) + pad},{max(lons) + pad}"


def overpass(query, tries=4):
    for attempt in range(tries):
        for server in SERVERS:
            try:
                resp = requests.post(server, data={"data": query}, headers={"User-Agent": "real-estate-deal-screen/1.0 (personal research)"}, timeout=150)
                if resp.status_code == 200:
                    return resp.json()["elements"]
                print(f"  {server.split('/')[2]}: HTTP {resp.status_code}")
            except requests.RequestException as exc:
                print(f"  {server.split('/')[2]}: {type(exc).__name__}")
        time.sleep(10 * (attempt + 1))
    raise SystemExit("Overpass is unavailable; try again later")


def point(e):
    c = e.get("center") or e
    return [round(c["lat"], 6), round(c["lon"], 6)]


def main():
    bbox = corridor_bbox()
    print("bbox", bbox)
    poi = json.loads(OUT.read_text()) if OUT.exists() and json.loads(OUT.read_text()).get("bbox") == bbox else {}
    poi.update({"source": "OpenStreetMap contributors (ODbL)", "bbox": bbox, "fetched": time.strftime("%Y-%m-%d")})
    queries = {
        "hospitals": f'nwr["amenity"="hospital"]({bbox});out center tags;',
        "supermarkets": f'nwr["shop"="supermarket"]({bbox});out center tags;',
        "junctions": f'node["highway"="motorway_junction"]({bbox});out;',
        "centers": f'node["place"~"^(city|town|village)$"]({bbox});out center tags;',
    }
    OUT.parent.mkdir(exist_ok=True)
    for name, q in queries.items():
        if name in poi:
            print(f"{name}: already cached ({len(poi[name])})")
            continue
        els = overpass(f"[out:json][timeout:120];{q}")
        poi[name] = [point(e) + [(e.get("tags") or {}).get("name", "")] for e in els]
        print(f"{name}: {len(els)}")
        OUT.write_text(json.dumps(poi))
        time.sleep(5)
    if "freeway" not in poi:
        ways = overpass(f'[out:json][timeout:150];way["highway"~"^(motorway|trunk)$"]({bbox});out geom;')
        poi["freeway"] = [[round(p["lat"], 5), round(p["lon"], 5)] for w in ways for p in (w.get("geometry") or [])]
        print(f"freeway: {len(ways)} ways, {len(poi['freeway'])} vertices")
    OUT.write_text(json.dumps(poi))
    print("wrote", OUT)


if __name__ == "__main__":
    sys.exit(main())
