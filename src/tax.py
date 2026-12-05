import json
import statistics
from collections import defaultdict
from pathlib import Path

from src.candidates import extract_detail_facts, tax_rate_from_facts
from src.geo import key


def _credible_observations(cache_dir, rules):
    """(lat, lon, rate) for every cached /details/byid response that gives a believable actual tax rate for an established home."""
    for path in Path(cache_dir).glob("details_*.json"):
        detail = json.loads(path.read_text()).get("detail", {})
        year = (detail.get("details") or {}).get("year_built")
        addr = detail.get("address") or {}
        rate = tax_rate_from_facts(extract_detail_facts({"detail": detail}), detail.get("list_price"), rules)
        if rate and rate >= rules["min_credible_rate_pct"] and year and year <= rules["max_year_built"] and addr.get("latitude") is not None:
            yield addr["latitude"], addr["longitude"], rate


def detail_points(cache_dir, rules):
    return sorted({(lat, lon) for lat, lon, _ in _credible_observations(cache_dir, rules)})


def observed_district_rates(cache_dir, geo_table, rules, min_homes=3):
    """Median actual tax rate (tax / assessment, percent) of established homes in each school district, from every cached details
    response. Within a district the rates are tight (e.g. McKinney ISD 1.75-1.77%), and the school district is the largest part of a
    Texas bill, so this beats a hand-typed city rate for new builds, whose own tax history is land-only."""
    by = defaultdict(list)
    for lat, lon, rate in _credible_observations(cache_dir, rules):
        found = geo_table.get(key(lat, lon))
        if found and found.get("isd"):
            by[found["isd"]].append(rate)
    return {isd: {"rate": round(statistics.median(v), 3), "n": len(v)} for isd, v in by.items() if len(v) >= min_homes}


def assumed_tax_rate(listing, district_rates, city_table, default):
    """(rate percent, how it was chosen) for a home whose own tax history is not usable."""
    found = district_rates.get(listing.get("isd"))
    if found:
        return found["rate"], f"district median of {found['n']} resales"
    return city_table.get(listing["city"], default), "city assumption"
