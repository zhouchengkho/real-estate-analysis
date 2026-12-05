"""Do duplexes cash-flow where houses do not? Scores cached multi-family listings (no API credits) using the RENTS THE LISTING TEXT STATES.

A size-based rent model cannot price duplexes: most listings have no square footage, and the pooled multi-family rentals (a few dozen,
many of them new apartments) overstated rent by about 50% when checked against the rents the listings themselves report (for example
3812 Hancock St: the model said $3,174, the leases are $891 + $1,050). So only duplexes whose text gives the actual rent of both units
(or a total) are scored; `STATED_RENT` holds those, read by hand from the descriptions (monthly total, both units). Re-read new listings
before adding to it. Management is charged per unit ($120 each), since the owner's $120 is for one door.

Needs the `duplexsale_*` cache files (propertyType Multi_Family, max $600k, 1 credit per city).

Run: python3 -I tools/duplex_scan.py
"""
import glob
import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from city_scan import score_cached_pool
from src.candidates import is_duplex, parse_sale_listing
from src.financials import monthly_mortgage_payment, score_candidate
from src.geo import apply_geo, lookup_places
from src.tax import assumed_tax_rate, observed_district_rates


# address -> (monthly rent for the whole building, what the text says). 'one side' means the other side is vacant or unstated and is doubled.
STATED_RENT = {
    "3812 Hancock St": (1941, "leased $891 (Section 8) + $1,050"),
    "2912 Nelson Dr": (1800, "separate parcel, one 3-bed house leased $1,800"),
    "2908 Nelson Dr": (1750, "separate parcel, one 3-bed house leased $1,750"),
    "1503 E Wells Ave": (1990, "both units leased $995"),
    "620 S Charles St": (2625, "leased $1,350 + $1,275"),
    "12517 Hornbeam Dr": (2900, "tenant-occupied, $2,900 gross"),
    "105 Garfield St": (3600, "both sides typically rent $1,800"),
    "7506 Amherst Dr Unit A and B": (3990, "one side leased $1,995, other doubled"),
    "615-617 E Carter St": (2600, "one side leased $1,300, other doubled"),
    "4533 Worth St": (2995, "gross scheduled rent $2,995"),
    "11912 Garden Terrace Dr": (3700, "one unit leased $1,850, other doubled"),
    "8910-8912 Greenmound Ave": (2520, "one side leased $1,260, other doubled"),
}


def unit_rents_by_beds():
    """Median asking rent per unit for each bedroom count, from the multi-family rental searches."""
    by = {}
    for path in glob.glob(str(ROOT / "cache" / "duplexrent_*.json")):
        for r in json.load(open(path))["searchResults"]:
            beds, price = r.get("beds") or r.get("beds_min"), r.get("list_price")
            if beds and price and 500 <= price <= 5000:
                by.setdefault(int(beds), []).append(price)
    return {beds: (statistics.median(v), len(v)) for beds, v in by.items()}


def duplex_listings(cfg):
    geo_path = ROOT / "cache" / "geo_lookup.json"
    listings = {}
    for path in glob.glob(str(ROOT / "cache" / "duplexsale_*.json")):
        for raw in json.load(open(path))["searchResults"]:
            listing = parse_sale_listing(raw)
            if is_duplex(listing) and listing["price"] and listing["beds"] and listing["year_built"]:
                listings[listing["property_id"]] = listing
    geo = lookup_places([(l["lat"], l["lon"]) for l in listings.values() if l.get("lat") is not None], geo_path)
    for l in listings.values():
        apply_geo(l, geo)
    return list(listings.values()), geo


def unified(cfg, min_year, corridor_only):
    """Duplexes and houses through the SAME pipeline path (rent model with imputed size, same financing, tax and screens), ranked together."""
    ok = {c.split(",")[0].strip().lower() for c in cfg["cities"]}
    houses = score_cached_pool(cfg, min_year_built=min_year) + (score_cached_pool(cfg, label_glob="sale_500000_y2000_2010_*.json", min_year_built=min_year, max_year_built=2010) if min_year < 2011 else [])
    dups = score_cached_pool(cfg, label_glob="duplexsale_*.json", min_year_built=min_year, allowed_types=("multi_family",))
    dups = [d for d in dups if is_duplex(d)]
    pool = [{**h, "kind": "house"} for h in houses] + [{**d, "kind": "duplex"} for d in dups]
    if corridor_only:
        pool = [h for h in pool if h["city"].lower() in ok]
    pool.sort(key=lambda h: -h["cash_on_cash_pct"])
    nd = sum(1 for h in pool if h["kind"] == "duplex")
    print(f"\nSAME PIPELINE, built {min_year}+, {'corridor towns only' if corridor_only else 'every cached town'}: {len(pool)} homes, {nd} of them duplexes")
    for rank, h in enumerate(pool, 1):
        if rank <= 12 or h["kind"] == "duplex":
            print(f"  #{rank:<4}{h['kind']:<7}{h['address'][:28]:<29}{h['city']:<11}${h['price']:>8,.0f} b{h['year_built']} rent ${h['estimated_monthly_rent']:>5,.0f} cap {h['cap_rate_pct']:.1f}% CF {h['monthly_cash_flow']:>+5.0f} CoC {h['cash_on_cash_pct']:+.1f}%")


def main():
    cfg = json.loads((ROOT / "config.json").read_text())
    a = cfg["assumptions"]
    rents = unit_rents_by_beds()
    listings, geo = duplex_listings(cfg)
    rates = observed_district_rates(ROOT / "cache", geo, cfg["tax_actual_rules"])
    bar = (1 - a["down_payment_pct"] / 100) * monthly_mortgage_payment(1.0, a["interest_rate_pct"], a["loan_term_years"]) * 12 * 100
    scored = []
    for l in listings:
        if l["address"] not in STATED_RENT:
            continue
        rent, source = STATED_RENT[l["address"]]
        units = 1 if l["address"].startswith(("2912 Nelson", "2908 Nelson")) else 2
        tax, _ = assumed_tax_rate(l, rates, a["property_tax_rate_pct_by_city"], a["property_tax_rate_pct"])
        mgmt = {"type": "flat", "value": 120 * units}
        pooled = 2 * rents[max(round(l["beds"] / 2), 1)][0] if max(round(l["beds"] / 2), 1) in rents else None
        scored.append({**l, "rent": rent, "source": source, "pooled": pooled, "tax": tax,
                       **score_candidate({**l, "hoa_monthly": 0}, monthly_rent=rent, assumptions={**a, "property_tax_rate_pct": tax, "management_fee": mgmt})})
    print(f"{len(listings)} duplexes in cache; {len(scored)} state their rents. Break-even yield {bar:.1f}%; median cap of those {statistics.median(s['cap_rate_pct'] for s in scored):.1f}%, "
          f"{sum(1 for s in scored if s['monthly_cash_flow'] > 0)} cash-flow at list price, {sum(1 for s in scored if s['cap_rate_pct'] > bar)} clear the bar")
    over = [s["pooled"] / s["rent"] for s in scored if s["pooled"]]
    print(f"pooled-rental rent estimate vs stated rent: median {statistics.median(over):.2f}x (the reason it is not used)")
    for label, lo, hi in (("built 2000+", 2000, 3000), ("1980-1999", 1980, 1999), ("before 1980", 0, 1979)):
        g = [s for s in scored if lo <= s["year_built"] <= hi]
        if g:
            print(f"  {label:<12}{len(g):>3} duplexes, median cap {statistics.median(s['cap_rate_pct'] for s in g):.1f}%, {sum(1 for s in g if s['monthly_cash_flow'] > 0)} cash-flow")
    print(f"\n{'address':<30}{'city':<11}{'price':>9}{'built':>6}{'rent':>7}{'tax%':>6}{'cap':>6}{'CF/mo':>7}{'CoC':>7}  basis")
    for s in sorted(scored, key=lambda s: -s["cash_on_cash_pct"]):
        print(f"{s['address'][:29]:<30}{s['city']:<11}{s['price']:>9,.0f}{s['year_built']:>6}{s['rent']:>7,.0f}{s['tax']:>6.2f}{s['cap_rate_pct']:>5.1f}%{s['monthly_cash_flow']:>+7.0f}{s['cash_on_cash_pct']:>+6.1f}%  {s['source']}")

    cfg = json.loads((ROOT / "config.json").read_text())
    for min_year, corridor_only in ((2011, True), (2011, False), (1990, False)):
        unified(cfg, min_year, corridor_only)


if __name__ == "__main__":
    main()
