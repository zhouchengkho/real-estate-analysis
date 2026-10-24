"""What does the market pay for location? Estimates, with uncertainty, from listings and rent comps already cached (no API credits).

For each feature it reports the effect of being near (25th-percentile distance) versus far (75th-percentile distance) on:
  * asking price  (what buyers pay),
  * asking rent   (what renters pay),
  * net = price effect - rent effect (the yield buyers give up for the feature, i.e. what a tie-break should be worth),
with 90% bootstrap intervals, and whether adding the features improves 10-fold cross-validated prediction at all.
Controls: log sqft, bedrooms, build year, and ZIP (so effects are within-ZIP "pockets") or city.

Run: python3 -I tools/fetch_poi.py   (once)   then   python3 -I tools/eval_location.py
"""
import glob
import json
import math
import random
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.candidates import parse_rent_comp, parse_sale_listing, screen_listing
from src.location import location_features, school_profile
from src.rent_model import solve, usable_comps

FEATURES = ["hospital", "supermarket", "freeway", "ramp", "center"]
B = 100
RNG = random.Random(7)


def load():
    cfg = json.loads((ROOT / "config.json").read_text())
    poi = json.loads((ROOT / "cache" / "osm_poi.json").read_text())
    f = cfg["filters"]
    allowed = {c.split(",")[0].strip().lower() for c in cfg["cities"]}
    sales = {}
    for path in glob.glob(str(ROOT / "cache" / "sale_500000_y2011_up_*.json")):
        for r in json.load(open(path))["searchResults"]:
            listing = parse_sale_listing(r)
            sales[(listing["address"], listing["zip"])] = listing
    sales = [s for s in sales.values() if s["lat"] and not screen_listing(
        s, max_price=f["max_price"], min_year_built=f["min_year_built"], exclude_patterns=cfg["exclude_description_patterns"], allowed_cities=allowed)]
    rents = []
    for path in glob.glob(str(ROOT / "cache" / "rent_y2011_*.json")):
        rents += [c for c in usable_comps([parse_rent_comp(r) for r in json.load(open(path))["searchResults"]]) if c.get("lat") and c.get("year_built") and c.get("zip")]
    for rec in sales + rents:
        rec["loc"] = location_features(rec["lat"], rec["lon"], poi)
    return sales, rents


def transform(rec, near_cut=0.3):
    loc = rec["loc"]
    return [math.log1p(loc[f + "_mi"]) for f in FEATURES] + [1.0 if loc["freeway_mi"] < near_cut else 0.0]


def design(records, fe_key, fe_levels, zscore, with_features):
    rows = []
    for r in records:
        row = [1.0, math.log(r["sqft"]), r["beds"] or 0, (min(r["year_built"], 2026) - 2015) / 10]
        row += [1.0 if r[fe_key] == z else 0.0 for z in fe_levels]
        if with_features:
            row += [(v - m) / sd if sd else 0 for v, (m, sd) in zip(transform(r), zscore)]
        rows.append(row)
    return rows


def fit(x, y, ridge=1.0):
    k = len(x[0])
    xtx = [[sum(row[i] * row[j] for row in x) + (ridge if i == j and i > 0 else 0) for j in range(k)] for i in range(k)]
    xty = [sum(row[i] * yy for row, yy in zip(x, y)) for i in range(k)]
    return solve(xtx, xty)


def predict(w, x):
    return [sum(a * b for a, b in zip(w, row)) for row in x]


def cv_mape(records, ytrans, fe_key, zscore, with_features, folds=10):
    levels = sorted({r[fe_key] for r in records})
    errors = []
    for k in range(folds):
        train = [r for i, r in enumerate(records) if i % folds != k]
        test = [r for i, r in enumerate(records) if i % folds == k]
        w = fit(design(train, fe_key, levels, zscore, with_features), [ytrans(r) for r in train])
        pred = predict(w, design(test, fe_key, levels, zscore, with_features))
        errors += [abs(math.exp(p - ytrans(r)) - 1) for p, r in zip(pred, test)]
    return statistics.mean(errors) * 100


def feature_effects(records, ytrans, fe_key, zscore, near_span):
    """Log-point effect of near-versus-far for each feature (+ the near-freeway flag), from one fit."""
    levels = sorted({r[fe_key] for r in records})
    w = fit(design(records, fe_key, levels, zscore, True), [ytrans(r) for r in records])
    coefs = w[-len(FEATURES) - 1:]
    effects = []
    for i, f in enumerate(FEATURES):
        (near, far), (m, sd) = near_span[f], zscore[i]
        effects.append(coefs[i] * ((near - m) / sd - (far - m) / sd))
    effects.append(coefs[-1])  # within 0.3 mi of a freeway versus not
    return effects


def bootstrap(records, ytrans, fe_key, zscore, near_span):
    draws = []
    for _ in range(B):
        sample = [RNG.choice(records) for _ in records]
        draws.append(feature_effects(sample, ytrans, fe_key, zscore, near_span))
    return draws


def pct(x):
    return (math.exp(x) - 1) * 100


def interval(values):
    s = sorted(values)
    return s[int(0.05 * len(s))], s[int(0.95 * len(s)) - 1]


def main():
    sales, rents = load()
    print(f"{len(sales)} for-sale listings and {len(rents)} rent comps with coordinates and location features\n")
    t = [transform(r) for r in sales]
    zscore = [(statistics.mean(col), statistics.pstdev(col)) for col in zip(*t)][: len(FEATURES)]
    near_span = {}
    for i, f in enumerate(FEATURES):
        col = sorted(row[i] for row in t)
        near_span[f] = (col[len(col) // 4], col[3 * len(col) // 4])
    print("Typical distances in the corridor (miles): near quarter -> far quarter")
    for f in FEATURES:
        n, fa = (math.expm1(v) for v in near_span[f])
        print(f"  {f:<12} {n:4.1f} -> {fa:4.1f}")
    names = [f"{f} (near vs far)" for f in FEATURES] + ["within 0.3 mi of a freeway"]

    y_price, y_rent = (lambda r: math.log(r["price"])), (lambda r: math.log(r["price"]))
    for spec, key in (("ZIP effects (pockets within a ZIP)", "zip"), ("city effects", "city")):
        # rent comps carry a ZIP but not always a clean city; use the ZIP's city from the sale listings
        zip_city = {s["zip"]: s["city"] for s in sales}
        for r in rents:
            r["city"] = zip_city.get(r["zip"], r.get("city") or "other")
        print(f"\n===== Controls: size, bedrooms, age, {spec} =====")
        for label, recs in (("for-sale asking price", sales), ("asking rent", rents)):
            base, full = cv_mape(recs, y_price, key, zscore, False), cv_mape(recs, y_price, key, zscore, True)
            print(f"{label}: 10-fold CV error {base:.1f}% without location features, {full:.1f}% with them ({base - full:+.2f} points)")
        price_draws = bootstrap(sales, y_price, key, zscore, near_span)
        rent_draws = bootstrap(rents, y_rent, key, zscore, near_span)
        price_pt = feature_effects(sales, y_price, key, zscore, near_span)
        rent_pt = feature_effects(rents, y_rent, key, zscore, near_span)
        print(f"\n{'':<28}{'buyers pay':>22}{'renters pay':>22}{'NET (price - rent)':>26}")
        for i, name in enumerate(names):
            pl, ph = interval([d[i] for d in price_draws])
            rl, rh = interval([d[i] for d in rent_draws])
            net = [a - b for a, b in zip((d[i] for d in price_draws), (d[i] for d in rent_draws))]
            nl, nh = interval(net)
            sig = "  <- clear" if nl > 0 or nh < 0 else ""
            print(f"{name:<28}{pct(price_pt[i]):>+7.1f}% [{pct(pl):+.1f},{pct(ph):+.1f}]{pct(rent_pt[i]):>+8.1f}% [{pct(rl):+.1f},{pct(rh):+.1f}]"
                  f"{pct(price_pt[i] - rent_pt[i]):>+8.1f}% [{pct(nl):+.1f},{pct(nh):+.1f}]{sig}")

    # schools: only homes whose /details response we already paid for
    by_id = {s["property_id"]: s for s in sales}
    rows = []
    for path in glob.glob(str(ROOT / "cache" / "details_*.json")):
        pid = Path(path).stem[len("details_"):]
        if pid in by_id:
            profile = school_profile(json.load(open(path))["detail"])
            if profile["score"] is not None:
                rows.append({**by_id[pid], "school": profile["score"]})
    print(f"\n===== Schools: {len(rows)} homes with details already fetched (small sample, wide intervals expected) =====")
    scores = sorted(r["school"] for r in rows)
    lo, hi = scores[len(scores) // 4], scores[3 * len(scores) // 4]
    levels = sorted({r["city"] for r in rows})

    def school_effect(sample):
        x = [[1.0, math.log(r["sqft"]), r["beds"] or 0, (min(r["year_built"], 2026) - 2015) / 10, r["school"]] + [1.0 if r["city"] == c else 0.0 for c in levels] for r in sample]
        return fit(x, [math.log(r["price"]) for r in sample])[4] * (hi - lo)
    point = school_effect(rows)
    draws = [school_effect([RNG.choice(rows) for _ in rows]) for _ in range(B)]
    low, high = interval(draws)
    print(f"school score {lo:.1f} (25th pct) vs {hi:.1f} (75th pct): asking price {pct(point):+.1f}%  90% CI [{pct(low):+.1f}, {pct(high):+.1f}]"
          f"{'  <- clear' if low > 0 or high < 0 else '  (not distinguishable from zero)'}")


if __name__ == "__main__":
    main()
