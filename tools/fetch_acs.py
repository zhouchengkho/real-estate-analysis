"""Fetch Census ACS 5-year tract data for the corridor's counties and map every cached listing/rent-comp coordinate to its tract.

Writes cache/acs_tracts.json ({geoid: {...}}) and cache/tract_lookup.json ({"lat,lon": geoid}). Needs CENSUS_API_KEY in .env (free, from
api.census.gov/data/key_signup.html). The coordinate-to-tract geocoder needs no key. Both are public U.S. Census Bureau services.

Run: python3 -I tools/fetch_acs.py
"""
import glob
import json
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.env import load_env

YEAR = 2023
COUNTIES = {"085": "Collin", "113": "Dallas", "121": "Denton"}
VARIABLES = {
    "B25004_002E": "vacant_for_rent", "B25004_002M": "vacant_for_rent_moe",
    "B25003_003E": "renter_occupied", "B25003_003M": "renter_occupied_moe",
    "B25003_002E": "owner_occupied", "B25064_001E": "median_gross_rent", "B19013_001E": "median_income",
}
HEADERS = {"User-Agent": "real-estate-deal-screen/1.0 (personal research)"}
ACS_OUT, LOOKUP_OUT = ROOT / "cache" / "acs_tracts.json", ROOT / "cache" / "tract_lookup.json"


def get_json(url, tries=4):
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=60) as r:
                return json.loads(r.read().decode())
        except Exception:
            time.sleep(2 * (attempt + 1))
    return None


def fetch_tracts(key):
    tracts = {}
    for code in COUNTIES:
        q = urllib.parse.urlencode({"get": "NAME," + ",".join(VARIABLES), "for": "tract:*", "in": f"state:48 county:{code}", "key": key})
        rows = get_json(f"https://api.census.gov/data/{YEAR}/acs/acs5?{q}")
        if not rows:
            raise SystemExit(f"ACS request failed for county {code} (is CENSUS_API_KEY valid and activated?)")
        header = rows[0]
        for row in rows[1:]:
            rec = dict(zip(header, row))
            geoid = "48" + rec["county"] + rec["tract"]
            tracts[geoid] = {VARIABLES[v]: (None if rec[v] in (None, "", "-666666666") else float(rec[v])) for v in VARIABLES}
            tracts[geoid]["county"] = COUNTIES[code]
    return tracts


def coordinates():
    pts = set()
    for pattern in ("sale_*.json", "rent*.json"):
        for path in glob.glob(str(ROOT / "cache" / pattern)):
            for r in json.load(open(path)).get("searchResults", []):
                a = r.get("address") or {}
                if a.get("latitude") is not None:
                    pts.add((round(a["latitude"], 4), round(a["longitude"], 4)))
    return sorted(pts)


def lookup(point):
    lat, lon = point
    q = urllib.parse.urlencode({"x": lon, "y": lat, "benchmark": "Public_AR_Current", "vintage": "Current_Current", "format": "json"})
    d = get_json(f"https://geocoding.geo.census.gov/geocoder/geographies/coordinates?{q}")
    try:
        return f"{lat},{lon}", d["result"]["geographies"]["Census Tracts"][0]["GEOID"]
    except (TypeError, KeyError, IndexError):
        return f"{lat},{lon}", None


def main():
    load_env(str(ROOT / ".env"))
    import os
    key = os.environ.get("CENSUS_API_KEY")
    if not key:
        raise SystemExit("Set CENSUS_API_KEY in .env")
    if not ACS_OUT.exists():
        ACS_OUT.parent.mkdir(exist_ok=True)
        ACS_OUT.write_text(json.dumps(fetch_tracts(key)))
    print("ACS tracts:", len(json.loads(ACS_OUT.read_text())))
    table = json.loads(LOOKUP_OUT.read_text()) if LOOKUP_OUT.exists() else {}
    todo = [p for p in coordinates() if f"{p[0]},{p[1]}" not in table]
    print(f"{len(todo)} coordinates to map to tracts ({len(table)} cached)")
    with ThreadPoolExecutor(max_workers=6) as pool:
        for i, (k, geoid) in enumerate(pool.map(lookup, todo), 1):
            table[k] = geoid
            if i % 200 == 0:
                LOOKUP_OUT.write_text(json.dumps(table))
                print(f"  {i}/{len(todo)}", flush=True)
    LOOKUP_OUT.write_text(json.dumps(table))
    print("mapped", sum(1 for v in table.values() if v), "of", len(table))


if __name__ == "__main__":
    main()
