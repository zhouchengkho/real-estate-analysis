import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

URL = "https://geocoding.geo.census.gov/geocoder/geographies/coordinates"
HEADERS = {"User-Agent": "real-estate-deal-screen/1.0 (personal research)"}


def key(lat, lon):
    return f"{round(lat, 4)},{round(lon, 4)}"


def _name(layer):
    return layer[0]["NAME"] if layer else None


def parse_geographies(geographies):
    """Pull the city limits, school district, county and tract out of a Census geocoder response."""
    place = _name(geographies.get("Incorporated Places") or [])
    suffix = next((s for s in (" city", " town", " borough") if place and place.endswith(s)), "")
    return {
        "place": place[: len(place) - len(suffix)] if place else place,
        "isd": _name(geographies.get("Unified School Districts") or []),
        "county": _name(geographies.get("Counties") or []),
        "tract": (geographies.get("Census Tracts") or [{}])[0].get("GEOID"),
    }


def lookup_one(point, tries=4, session=None):
    """Free U.S. Census Bureau geocoder: which city limits, school district and tract contain this coordinate. None if it keeps failing."""
    lat, lon = point
    http = session or requests
    for attempt in range(tries):
        try:
            resp = http.get(URL, params={"x": lon, "y": lat, "benchmark": "Public_AR_Current", "vintage": "Current_Current",
                                         "layers": "all", "format": "json"}, headers=HEADERS, timeout=60)
            if resp.status_code == 200:
                return parse_geographies(resp.json()["result"]["geographies"])
        except (requests.RequestException, KeyError, ValueError):
            pass
        time.sleep(2 * (attempt + 1))
    return None


def lookup_places(points, cache_path, workers=6, fetch=lookup_one):
    """Geography for each (lat, lon), cached in `cache_path` so each coordinate is looked up once. Failed lookups are not cached."""
    cache_path = Path(cache_path)
    table = json.loads(cache_path.read_text()) if cache_path.exists() else {}
    todo = sorted({p for p in points if key(*p) not in table})
    if todo:
        print(f"  looking up city limits and school district for {len(todo)} new coordinates (free Census service)...", flush=True)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for point, result in zip(todo, pool.map(fetch, todo)):
                if result is not None:
                    table[key(*point)] = result
        cache_path.parent.mkdir(exist_ok=True)
        cache_path.write_text(json.dumps(table))
    return table


def apply_geo(listing, table):
    """Relabel a listing with its real city limits and school district. The city on a listing is a mailing or agent-entered name
    (57 'McKinney' homes were inside Princeton). Homes outside any city limits keep their postal city and are marked unincorporated."""
    found = table.get(key(listing["lat"], listing["lon"])) if listing.get("lat") is not None else None
    listing["postal_city"] = listing["city"]
    listing["isd"] = found["isd"] if found else None
    listing["incorporated"] = bool(found["place"]) if found else None
    if found and found["place"]:
        listing["city"] = found["place"]
    return listing


def same_district(a, b):
    """Census and Realtor spell district names differently ('McKinney' vs 'Mckinney'); unknown districts never match."""
    return bool(a and b and a.strip().casefold() == b.strip().casefold())
