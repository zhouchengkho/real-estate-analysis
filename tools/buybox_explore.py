"""Where in the buy box does cash flow live? Slices every cached, screened listing by price, size, bedrooms, age, new-versus-resale and
asking-price softness, and by what the owner could change about financing (no API credits).

For each slice: homes, median cap rate, how many clear the break-even yield, how many cash-flow outright, best cash-on-cash, and the
median discount from list needed to break even. Uses the same rent model, tax rule and financing as the pipeline, with the default HOA,
so it is a screen of the pool, not a shortlist.

Run: python3 -I tools/buybox_explore.py [--all-towns]     (default: the corridor towns only)
"""
import copy
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from city_scan import score_cached_pool
from src.financials import monthly_mortgage_payment, score_candidate


def band(value, edges, labels):
    for edge, label in zip(edges, labels):
        if value < edge:
            return label
    return labels[-1]


DIMENSIONS = {
    "price": lambda h: band(h["price"], [200e3, 250e3, 300e3, 350e3, 400e3, 450e3, 1e12], ["<200k", "200-250k", "250-300k", "300-350k", "350-400k", "400-450k", "450-500k"]),
    "size (sqft)": lambda h: band(h["sqft"], [1200, 1500, 1800, 2100, 2400, 2800, 1e9], ["<1200", "1200-1500", "1500-1800", "1800-2100", "2100-2400", "2400-2800", "2800+"]),
    "bedrooms": lambda h: band(h["beds"] or 0, [3, 4, 5, 99], ["<3", "3", "4", "5+"]),
    "price per sqft": lambda h: band(h["price"] / h["sqft"], [120, 140, 160, 180, 200, 1e9], ["<120", "120-140", "140-160", "160-180", "180-200", "200+"]),
    "year built": lambda h: band(h["year_built"], [2001, 2006, 2011, 2016, 2021, 2024, 3000], ["2000", "2001-05", "2006-10", "2011-15", "2016-20", "2021-23", "2024+"]),
    "new build": lambda h: "new build" if h.get("is_new_construction") else "resale",
    "price cut": lambda h: "cut" if h.get("price_reduced_amount") else "no cut",
}


def stats(homes, bar):
    caps = sorted(h["cap_rate_pct"] for h in homes)
    return {"n": len(homes), "median_cap": statistics.median(caps), "clear": sum(1 for c in caps if c > bar), "positive": sum(1 for h in homes if h["monthly_cash_flow"] > 0),
            "best_coc": max(h["cash_on_cash_pct"] for h in homes), "median_discount": statistics.median(max(h["discount_needed_pct"], 0) for h in homes)}


def table(title, groups, bar, order=None):
    print(f"\n{title}\n{'slice':<14}{'homes':>6}{'median cap':>11}{'clear bar':>10}{'cash-flow>0':>12}{'best CoC':>10}{'median off-list to break even':>31}")
    for name in order or sorted(groups):
        if len(groups.get(name, [])) < 5:
            continue
        s = stats(groups[name], bar)
        print(f"{name:<14}{s['n']:>6}{s['median_cap']:>10.1f}%{s['clear']:>10}{s['positive']:>12}{s['best_coc']:>+9.1f}%{s['median_discount']:>30.0f}%")


def breakeven_yield(a):
    return (1 - a["down_payment_pct"] / 100) * monthly_mortgage_payment(1.0, a["interest_rate_pct"], a["loan_term_years"]) * 12 * 100


def rescored(homes, assumptions):
    out = []
    for h in homes:
        rent = h["estimated_monthly_rent"]
        out.append({**h, **score_candidate({**h, "hoa_monthly": assumptions["hoa_default_monthly"]}, monthly_rent=rent,
                                           assumptions={**assumptions, "property_tax_rate_pct": h["tax_rate_pct"]})})
    return out


def main(all_towns=False):
    cfg = json.loads((ROOT / "config.json").read_text())
    a = cfg["assumptions"]
    corridor = {c.split(",")[0].strip().lower() for c in cfg["cities"]}
    newer = score_cached_pool(cfg)
    older = score_cached_pool(cfg, label_glob="sale_500000_y2000_2010_*.json", min_year_built=2000, max_year_built=2010)
    pool = [h for h in newer + older if all_towns or h["city"].lower() in corridor]
    bar = breakeven_yield(a)
    print(f"{len(pool)} homes ({'all cached towns' if all_towns else 'corridor towns'}); break-even yield at {a['interest_rate_pct']}% and {a['down_payment_pct']:.0f}% down is {bar:.1f}%.")
    print(f"overall: {stats(pool, bar)}")
    for title, key in DIMENSIONS.items():
        groups = defaultdict(list)
        for h in pool:
            groups[key(h)].append(h)
        table(f"BY {title.upper()}", groups, bar, order=list(dict.fromkeys(key(h) for h in sorted(pool, key=lambda h: (h["price"] if title == "price" else h["sqft"] if title.startswith("size") else (h["beds"] or 0) if title == "bedrooms" else h["price"] / h["sqft"] if title == "price per sqft" else h["year_built"] if title == "year built" else 0)))))
    groups = defaultdict(list)
    for h in pool:
        groups[h["city"]].append(h)
    table("BY CITY", groups, bar, order=sorted(groups, key=lambda c: -stats(groups[c], bar)["median_cap"]))

    print("\nFINANCING AND PRICE LEVERS (same homes, each change alone, then combined):")
    print(f"{'scenario':<46}{'cash-flow>0':>12}{'best CoC':>10}{'median CoC':>11}{'median $/mo':>12}")
    scenarios = [("as modelled", {}, 1.0)]
    for pct in (35, 50):
        scenarios.append((f"{pct}% down", {"down_payment_pct": float(pct)}, 1.0))
    for rate in (7.0, 6.5, 6.0):
        scenarios.append((f"rate {rate}%", {"interest_rate_pct": rate}, 1.0))
    for off in (0.95, 0.90, 0.85):
        scenarios.append((f"offer {round((1 - off) * 100)}% under list", {}, off))
    scenarios += [("rate 6.5% + 10% under list", {"interest_rate_pct": 6.5}, 0.90), ("35% down + 10% under list", {"down_payment_pct": 35.0}, 0.90),
                  ("35% down + rate 6.5% + 10% under list", {"down_payment_pct": 35.0, "interest_rate_pct": 6.5}, 0.90)]
    for name, changes, price_factor in scenarios:
        scenario_a = {**copy.deepcopy(a), **changes}
        scored = rescored([{**h, "price": h["price"] * price_factor} for h in pool], scenario_a)
        cocs = [h["cash_on_cash_pct"] for h in scored]
        print(f"{name:<46}{sum(1 for h in scored if h['monthly_cash_flow'] > 0):>12}{max(cocs):>+9.1f}%{statistics.median(cocs):>+10.1f}%{statistics.median(h['monthly_cash_flow'] for h in scored):>+12,.0f}")

    print("\nTOP 12 BY CASH-ON-CASH IN THIS POOL (default HOA, district-median tax):")
    for h in sorted(pool, key=lambda h: -h["cash_on_cash_pct"])[:12]:
        print(f"  {h['address'][:26]:<27}{h['city']:<11}${h['price']:>8,.0f} {h['sqft']:>5,.0f}sf built {h['year_built']}  rent ${h['estimated_monthly_rent']:>5,.0f}  CF ${h['monthly_cash_flow']:>+5,.0f}  CoC {h['cash_on_cash_pct']:+.1f}%")


if __name__ == "__main__":
    main("--all-towns" in sys.argv)
