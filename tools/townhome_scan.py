"""Do townhomes and condos cash-flow where houses do not? They cost less per door, but pay a bigger HOA.

Spends API credits: about 1 per corridor town for the for-sale search (cached as townsale_*; towns already cached cost nothing). Then
scores them with the pipeline's rent model, corrected by how that model does on the townhome rentals it was fit on, under a range of HOA fees
(the listing search does not include HOA, so the real number needs a /details call per candidate).

Run: python3 -I tools/townhome_scan.py
"""
import json
import os
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from city_scan import score_cached_pool
from src.candidates import parse_rent_comp
from src.env import load_env
from src.pipeline import Caller, slug
from src.realtor_client import search_listings
from src.rent_model import RentModel, usable_comps
from src.request_budget import RequestBudget

TYPES = ("single_family", "multi_family", "townhomes", "condos", "condo", "townhome")


def townhome_bias(cfg):
    """Mean of (actual / modelled) rent over townhome rentals in the comps, in-sample: the model has no property-type term."""
    import glob
    comps, seen = [], set()
    for path in sorted(glob.glob(str(ROOT / "cache" / "rent_y*.json"))) + sorted(glob.glob(str(ROOT / "cache" / "rentlocal_*.json"))):
        for raw in json.load(open(path))["searchResults"]:
            if raw["property_id"] not in seen:
                seen.add(raw["property_id"])
                c = parse_rent_comp(raw)
                if usable_comps([c]):
                    comps.append({**c, "townhome": raw.get("property_type") == "townhomes"})
    model = RentModel(comps, spatial=None, **cfg["rent"].get("model", {}))
    ratios = [c["price"] / model.predict_listing({**c, "property_type": "single_family", "realtor_estimate": c.get("realtor_estimate") or c["price"] * 90})[0] for c in comps if c["townhome"]]
    return statistics.median(ratios), len(ratios)


def main():
    cfg = json.loads((ROOT / "config.json").read_text())
    load_env(str(ROOT / ".env"))
    f = cfg["filters"]
    caller = Caller(RequestBudget(ROOT / ".request_budget.json", 250), ROOT / "cache", False, cfg["cache_ttl_days"])
    for city in cfg["cities"]:
        for page in range(1, 4):
            raw = caller.call("sale", f"townsale_{f['max_price']}_y{f['min_year_built']}_up_{slug(city)}_p{page}", search_listings, os.environ["REALTYAPI_API_KEY"], city,
                              search_type="For_Sale", page=page, propertyType="Townhome,Condo", priceRange=f"max:{f['max_price']}",
                              yearBuiltRange=f"min:{f['min_year_built']}", pending="false")
            if not raw.get("nextPage"):
                break
    bias, n = townhome_bias(cfg)
    print(f"model vs {n} townhome rentals: actual/modelled median {bias:.3f}")
    corridor = {c.split(",")[0].strip().lower() for c in cfg["cities"]}
    for hoa in (150, 250, 350):
        pool = [h for h in score_cached_pool(cfg, label_glob="townsale_*.json", allowed_types=TYPES, hoa_monthly=hoa, rent_factor=bias) if h["city"].lower() in corridor]
        caps = [h["cap_rate_pct"] for h in pool]
        print(f"\nHOA ${hoa}/mo: {len(pool)} townhomes/condos; median cap {statistics.median(caps):.1f}%, {sum(1 for h in pool if h['monthly_cash_flow'] > 0)} cash-flow, best CoC {max(h['cash_on_cash_pct'] for h in pool):+.1f}%")
        if hoa == 250:
            for h in sorted(pool, key=lambda h: -h["cash_on_cash_pct"])[:10]:
                print(f"  {h['address'][:28]:<29}{h['city']:<11}{h['property_type']:<10}${h['price']:>8,.0f} {h['sqft']:>5,.0f}sf built {h['year_built']} rent ${h['estimated_monthly_rent']:>5,.0f} CF ${h['monthly_cash_flow']:>+5,.0f} CoC {h['cash_on_cash_pct']:+.1f}%")


if __name__ == "__main__":
    main()
