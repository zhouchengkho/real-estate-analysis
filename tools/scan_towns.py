"""Which towns have the best cash-flow potential? Fetches each town's listings and rents, samples real tax bills, and scores every home.

Spends API credits (about 1 per sale-search page, 1 per town for rent comps, and a handful of /details/byid calls per town to learn real
property tax rates by school district). Everything lands in cache/ under the pipeline's own labels, so a town that is later added to
config.json reuses it. Towns already in the cache cost nothing.

Run: python3 -I tools/scan_towns.py "Keller, TX" "Sherman, TX" ... [--tag=_ring]   (no towns: the default list below; --tag names the output files)
"""
import json
import os
import random
import statistics
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.candidates import rent_model_input, extract_detail_facts, implausibly_cheap, parse_rent_comp, screen_listing
from src.env import load_env
from src.financials import monthly_mortgage_payment, score_candidate
from src.geo import apply_geo, key, lookup_places
from src.neighborhoods import group_neighborhoods
from src.pipeline import Caller, fetch_rent_comps, fetch_sale_listings
from src.realtor_client import get_details
from src.rent_model import RentModel, usable_comps
from src.request_budget import RequestBudget
from src.tax import assumed_tax_rate, detail_points, observed_district_rates

DEFAULT_TOWNS = [
    "Keller, TX", "Lewisville, TX", "Forney, TX", "Sherman, TX", "Little Elm, TX",           # the owner's suggestions
    "Princeton, TX", "Anna, TX", "Van Alstyne, TX", "Howe, TX", "Denison, TX", "Royse City, TX", "Fate, TX", "Rockwall, TX",
    "Wylie, TX", "Lavon, TX", "Aubrey, TX", "Denton, TX", "The Colony, TX", "Flower Mound, TX", "Northlake, TX",
]


def pick_samples(listings, per_group, max_year_built, already, seed=7):
    """Up to `per_group` established homes (built no later than max_year_built; new builds have land-only tax history) per group, skipping
    those whose details are already cached. Deterministic for a given seed."""
    rng = random.Random(seed)
    groups = defaultdict(list)
    for l in listings:
        if l["year_built"] <= max_year_built and l["property_id"] not in already and l.get("lat") is not None:
            groups[l.get("isd") or l["city"]].append(l)
    chosen = []
    for _, homes in sorted(groups.items()):
        rng.shuffle(homes)
        chosen += homes[:per_group]
    return chosen


def town_rows(scored, corridor, bar, neighborhood_radius=0.75):
    by = defaultdict(list)
    for s in scored:
        by[s["city"]].append(s)
    rows = []
    for city, homes in by.items():
        caps = sorted(h["cap_rate_pct"] for h in homes)
        needed = sorted(max(h["discount_needed_pct"], 0) for h in homes)
        rows.append({
            "city": city, "corridor": city.lower() in corridor, "homes": len(homes), "median_price": statistics.median(h["price"] for h in homes),
            "rent_to_price": statistics.median(h["estimated_monthly_rent"] / h["price"] * 100 for h in homes),
            "median_cap": statistics.median(caps), "p90_cap": caps[int(0.9 * (len(caps) - 1))], "clear_bar": sum(1 for c in caps if c > bar),
            "within_10pct": sum(1 for d in needed if d <= 10), "p10_discount": needed[int(0.1 * (len(needed) - 1))],
            "median_tax": statistics.median(h["tax_rate_pct"] for h in homes), "best_coc": max(h["cash_on_cash_pct"] for h in homes),
            "neighborhoods_within_10pct": len(group_neighborhoods(
                sorted((h for h in homes if max(h["discount_needed_pct"], 0) <= 10), key=lambda h: -h["cash_on_cash_pct"]), neighborhood_radius)),
        })
    return sorted(rows, key=lambda r: (-r["median_cap"]))


def main(towns, tag=""):
    cfg = json.loads((ROOT / "config.json").read_text())
    load_env(str(ROOT / ".env"))
    api_key = os.environ["REALTYAPI_API_KEY"]
    a, f, rules = cfg["assumptions"], cfg["filters"], cfg["tax_actual_rules"]
    corridor = [c for c in cfg["cities"]]
    everyone = corridor + [t for t in towns if t not in corridor]
    scan_cfg = {**cfg, "cities": everyone, "rent": {**cfg["rent"], "fetch_cities": everyone}}
    caller = Caller(RequestBudget(ROOT / ".request_budget.json", 250), ROOT / "cache", False, cfg["cache_ttl_days"])

    print(f"Fetching for-sale listings and rent comps for {len(everyone)} towns (cached ones are free)...")
    listings = fetch_sale_listings(caller, api_key, scan_cfg)
    comps_by_city = fetch_rent_comps(caller, api_key, scan_cfg)
    comps = [c for v in comps_by_city.values() for c in v]
    seen = {c["property_id"] for c in comps}
    for label in caller.fresh_labels("rentlocal_", "rent"):
        for comp in usable_comps([parse_rent_comp(r) for r in caller.read(label).get("searchResults", [])]):
            if comp["property_id"] not in seen:
                seen.add(comp["property_id"])
                comps.append(comp)

    deduped = {(l["address"], l["zip"]): l for l in listings}
    cache = ROOT / "cache"
    points = [(l["lat"], l["lon"]) for l in deduped.values() if l.get("lat") is not None] + detail_points(cache, rules)
    geo = lookup_places(points, cache / "geo_lookup.json")
    for l in deduped.values():
        apply_geo(l, geo)
    cheap_ids = implausibly_cheap(list(deduped.values()), f["min_price_per_sqft_ratio"])
    homes = [l for l in deduped.values() if not screen_listing(l, max_price=f["max_price"], min_year_built=f["min_year_built"], cheap_ids=cheap_ids, exclude_foreclosures=f.get("exclude_foreclosures", True),
                                                                exclude_patterns=cfg["exclude_description_patterns"], allowed_cities=None)]
    print(f"{len(homes)} homes pass the price, age and content filters across {len({h['city'] for h in homes})} real cities")

    # Real tax rates by school district: sample established homes until each district has at least 3 credible observations.
    for round_number, per_group in ((1, 4), (2, 4)):
        counts = {isd: v["n"] for isd, v in observed_district_rates(cache, geo, rules, min_homes=1).items()}
        needy = {h["isd"] for h in homes if h.get("isd") and counts.get(h["isd"], 0) < 3}
        pool = [h for h in homes if h.get("isd") in needy]
        picks = pick_samples(pool, per_group, rules["max_year_built"], set(), seed=round_number)
        picks = [p for p in picks if not (cache / f"details_{p['property_id']}.json").exists()]
        print(f"tax sampling round {round_number}: {len(needy)} school districts below 3 observations, {len(picks)} detail calls")
        for p in picks:
            caller.call("details", f"details_{p['property_id']}", get_details, api_key, p["property_id"])
        geo = lookup_places(points + detail_points(cache, rules), cache / "geo_lookup.json")
    district_rates = observed_district_rates(cache, geo, rules)

    model = RentModel(comps, spatial=cfg["rent"].get("spatial"), **cfg["rent"].get("model", {}))
    scored = []
    for l in homes:
        modeled, _ = rent_model_input(l)
        rent = model.predict_listing(modeled)[0]
        tax, basis = assumed_tax_rate(l, district_rates, a["property_tax_rate_pct_by_city"], a["property_tax_rate_pct"])
        scored.append({**score_candidate({**l, "hoa_monthly": a["hoa_default_monthly"]}, monthly_rent=rent, assumptions={**a, "property_tax_rate_pct": tax}),
                       "tax_rate_pct": tax, "tax_basis": basis})
    bar = (1 - a["down_payment_pct"] / 100) * monthly_mortgage_payment(1.0, a["interest_rate_pct"], a["loan_term_years"]) * 12 * 100
    print(f"\nBreak-even yield at {a['interest_rate_pct']}% and {a['down_payment_pct']:.0f}% down: {bar:.1f}%. Tax: {len(district_rates)} districts with real rates; "
          f"others use the city table ({a['property_tax_rate_pct']}% default).\n")
    print(f"{'city':<16}{'corridor':<9}{'homes':>6}{'median $':>10}{'rent/price':>11}{'tax %':>7}{'median cap':>11}{'top-10% cap':>12}{'clear bar':>10}{'<=10% off':>10}{'in N areas':>11}{'best-decile discount':>22}")
    for r in town_rows(scored, {c.split(",")[0].lower() for c in corridor}, bar, cfg["neighborhood"]["radius_miles"]):
        if r["homes"] < 3:
            continue
        print(f"{r['city']:<16}{'yes' if r['corridor'] else '':<9}{r['homes']:>6}{r['median_price']:>10,.0f}{r['rent_to_price']:>10.2f}%{r['median_tax']:>7.2f}"
              f"{r['median_cap']:>10.1f}%{r['p90_cap']:>11.1f}%{r['clear_bar']:>10}{r['within_10pct']:>10}{r['neighborhoods_within_10pct']:>11}{r['p10_discount']:>21.0f}%")
    out = ROOT / "runs" / f"town_scan{tag}.json"
    out.write_text(json.dumps(town_rows(scored, {c.split(",")[0].lower() for c in corridor}, bar, cfg["neighborhood"]["radius_miles"]), indent=1))
    best = sorted(scored, key=lambda h: -h["cash_on_cash_pct"])
    (ROOT / "runs" / f"town_scan_best_homes{tag}.json").write_text(json.dumps([{k: h.get(k) for k in ("address", "city", "isd", "price", "sqft", "year_built", "estimated_monthly_rent", "monthly_cash_flow", "cash_on_cash_pct", "discount_needed_pct", "tax_rate_pct", "tax_basis", "mud_pid_mentioned", "list_date", "url")} for h in best[:150]], indent=1))
    print(f"\nwrote {out}")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--tag=")]
    tag = next((a[6:] for a in sys.argv[1:] if a.startswith("--tag=")), "")
    main(args or DEFAULT_TOWNS, tag)
