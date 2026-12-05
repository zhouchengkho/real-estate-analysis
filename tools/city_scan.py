"""How does each town look? Scores every cached for-sale listing by its REAL city limits, including towns outside the corridor (no API credits).

Uses the same rent model, tax rule and financing as the pipeline, with the default HOA, so it is a screen of the whole cached pool, not a
shortlist. A town is worth adding to the corridor when its homes clear the break-even yield more often, or its median yield is clearly higher.

Run: python3 -I tools/city_scan.py
"""
import glob
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.candidates import impute_duplex_sqft, implausibly_cheap, parse_rent_comp, parse_sale_listing, rent_model_input, screen_listing
from src.financials import monthly_mortgage_payment, score_candidate
from src.geo import apply_geo
from src.rent_model import RentModel, usable_comps
from src.tax import assumed_tax_rate, observed_district_rates


def summarize_places(scored, corridor, bar):
    """One row per real city: how many homes, how they price and yield, and how many clear the break-even yield `bar` (percent)."""
    by = defaultdict(list)
    for s in scored:
        by[s["city"]].append(s)
    rows = []
    for city, homes in by.items():
        caps = [h["cap_rate_pct"] for h in homes]
        rows.append({
            "city": city, "in_corridor": city.lower() in corridor, "homes": len(homes),
            "median_price": statistics.median(h["price"] for h in homes),
            "median_ppsf": statistics.median(h["price"] / h["sqft"] for h in homes),
            "rent_to_price": statistics.median(h["estimated_monthly_rent"] / h["price"] * 100 for h in homes),
            "median_cap": statistics.median(caps), "best_cap": max(caps), "clear_bar": sum(1 for c in caps if c > bar),
            "best_coc": max(h["cash_on_cash_pct"] for h in homes),
        })
    return sorted(rows, key=lambda r: -r["homes"])


def score_cached_pool(cfg, label_glob=None, min_year_built=None, max_year_built=None, allowed_types=("single_family", "multi_family"), hoa_monthly=None, rent_factor=1.0):
    """Every cached for-sale listing that passes the screens, scored like the pipeline does, each row = listing fields + financials."""
    a, f, rules = cfg["assumptions"], cfg["filters"], cfg["tax_actual_rules"]
    min_year = min_year_built or f["min_year_built"]
    geo = json.loads((ROOT / "cache" / "geo_lookup.json").read_text())
    listings = {}
    for path in glob.glob(str(ROOT / "cache" / (label_glob or f"sale_{f['max_price']}_y{f['min_year_built']}_up_*.json"))):
        for raw in json.load(open(path))["searchResults"]:
            listing = parse_sale_listing(raw)
            listings[(listing["address"], listing["zip"])] = apply_geo(listing, geo)
    comps, seen = [], set()
    for path in sorted(glob.glob(str(ROOT / "cache" / "rent_y*.json"))) + sorted(glob.glob(str(ROOT / "cache" / "rentlocal_*.json"))):
        for raw in json.load(open(path))["searchResults"]:
            if raw["property_id"] not in seen:
                seen.add(raw["property_id"])
                comps += usable_comps([parse_rent_comp(raw)])
    model = RentModel(comps, spatial=cfg["rent"].get("spatial"), **cfg["rent"].get("model", {}))
    district_rates = observed_district_rates(ROOT / "cache", geo, rules)
    impute_duplex_sqft(list(listings.values()))
    scored = []
    cheap_ids = implausibly_cheap(list(listings.values()), f["min_price_per_sqft_ratio"])
    for l in listings.values():
        if screen_listing(l, max_price=f["max_price"], min_year_built=min_year, exclude_patterns=cfg["exclude_description_patterns"], allowed_cities=None, cheap_ids=cheap_ids,
                         exclude_foreclosures=f.get("exclude_foreclosures", True), allowed_types=allowed_types):
            continue
        if max_year_built and l["year_built"] > max_year_built:
            continue
        modeled, _ = rent_model_input(l)
        rent = model.predict_listing(modeled)[0] * rent_factor
        tax, _ = assumed_tax_rate(l, district_rates, a["property_tax_rate_pct_by_city"], a["property_tax_rate_pct"])
        scored.append({**l, **score_candidate({**l, "hoa_monthly": hoa_monthly if hoa_monthly is not None else a["hoa_default_monthly"]}, monthly_rent=rent, assumptions={**a, "property_tax_rate_pct": tax}), "tax_rate_pct": tax})
    return scored


def main():
    cfg = json.loads((ROOT / "config.json").read_text())
    a, f = cfg["assumptions"], cfg["filters"]
    scored = score_cached_pool(cfg)
    corridor = {c.split(",")[0].strip().lower() for c in cfg["cities"]}
    bar = (1 - a["down_payment_pct"] / 100) * monthly_mortgage_payment(1.0, a["interest_rate_pct"], a["loan_term_years"]) * 12 * 100
    print(f"Searched cities (config.json): {', '.join(c.split(',')[0] for c in cfg['cities'])}")
    print(f"{len(scored)} cached listings at or under ${f['max_price']:,} built {f['min_year_built']}+, scored by real city limits. "
          f"Break-even yield at {a['interest_rate_pct']}% and {a['down_payment_pct']:.0f}% down: {bar:.1f}%.\n")
    print(f"{'city':<16}{'in corridor':<13}{'homes':>6}{'median price':>14}{'$/sqft':>8}{'rent/price':>12}{'median cap':>11}{'best cap':>10}{'clear bar':>10}{'best CoC':>10}")
    for r in summarize_places(scored, corridor, bar):
        print(f"{r['city']:<16}{'yes' if r['in_corridor'] else 'NO':<13}{r['homes']:>6}{r['median_price']:>14,.0f}{r['median_ppsf']:>8,.0f}{r['rent_to_price']:>11.2f}%"
              f"{r['median_cap']:>10.1f}%{r['best_cap']:>9.1f}%{r['clear_bar']:>10}{r['best_coc']:>+9.1f}%")


if __name__ == "__main__":
    main()
