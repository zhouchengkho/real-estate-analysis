"""Which extra information makes rent estimates more accurate, and how accurate can they get? (cached data only, no API credits)

1. Noise floor: pairs of near-identical rentals (same ZIP, bedrooms, build year, size within 3%, within 0.4 mi) are the same product, so
   how much their asking rents differ is error no model of home characteristics can remove.
2. Each candidate feature is added to the production model (size, bedrooms, age, ZIP) and scored with 10-fold cross-validation; the
   gain is a paired comparison per rental, so it comes with a standard error.
3. A greedy combination of the features that help, and what the nearby-rentals adjustment adds on top.

Run: python3 -I tools/eval_rent_features.py
"""
import glob
import json
import math
import random
import re
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.candidates import parse_rent_comp
from src.location import miles_between
from src.rent_model import solve, usable_comps

TODAY = None
KEYWORDS = {
    "pool": r"\bpool\b", "updated": r"updated|renovated|remodel|new (?:flooring|paint|carpet|appliances)|granite|quartz",
    "fenced": r"fenced|fence", "smart": r"smart home|nest|ring doorbell", "yard_service": r"lawn|yard (?:care|maintenance)",
    "pets_ok": r"pet[- ]friendly|pets? (?:allowed|welcome)", "newbuild": r"new construction|brand new|never lived",
    "pro_manager": r"property management|managed by|apply (?:online|today)|tenant screening",
}


def load():
    import datetime
    global TODAY
    TODAY = datetime.date.today()
    seen, comps = set(), []
    for path in sorted(glob.glob(str(ROOT / "cache" / "rent_y2011_*.json"))) + sorted(glob.glob(str(ROOT / "cache" / "rentlocal_*.json"))):
        for raw in json.load(open(path))["searchResults"]:
            if raw["property_id"] in seen:
                continue
            seen.add(raw["property_id"])
            c = parse_rent_comp(raw)
            if not (usable_comps([c]) and c.get("lat") and c.get("zip") and c.get("year_built")):
                continue
            text = (raw.get("description_text") or "").lower()
            c.update({
                "estimate": raw.get("estimate"), "lot": raw.get("lot_sqft"), "photos": raw.get("photo_count") or 0,
                "specials": bool(raw.get("has_specials")), "mgr": raw.get("source_type") == "unit_rental" or
                any(a.get("type") == "management" for a in raw.get("advertisers") or []),
                "townhome": raw.get("property_type") == "townhomes", "reduced": bool(raw.get("price_reduced_amount")),
                "age_days": (TODAY - datetime.date.fromisoformat(raw["list_date"][:10])).days if raw.get("list_date") else None,
                "pets": bool((raw.get("pet_policy") or {}).get("dogs") or (raw.get("pet_policy") or {}).get("cats")),
                "baths_n": c.get("baths"), "text_len": len(text), **{f"kw_{k}": bool(re.search(p, text)) for k, p in KEYWORDS.items()},
            })
            comps.append(c)
    return comps


def noise_floor(comps):
    diffs = []
    for i, a in enumerate(comps):
        for b in comps[i + 1:]:
            if (a["zip"], round(a["beds"]), a["year_built"]) != (b["zip"], round(b["beds"]), b["year_built"]):
                continue
            if abs(math.log(a["sqft"] / b["sqft"])) > 0.03 or miles_between(a["lat"], a["lon"], b["lat"], b["lon"]) > 0.4:
                continue
            diffs.append(math.log(a["price"] / b["price"]))
    if len(diffs) < 10:
        return None, len(diffs)
    return statistics.pstdev(diffs) / math.sqrt(2), len(diffs)


def feature_values(c, name, medians):
    if name == "value":
        return [math.log(c["estimate"] if c.get("estimate") else medians["estimate"])]
    if name == "baths":
        return [c["baths_n"] if c.get("baths_n") else medians["baths"]]
    if name == "lot":
        return [math.log(c["lot"] if c.get("lot") else medians["lot"]), 0.0 if c.get("lot") else 1.0]
    if name == "age_days":
        return [(c["age_days"] if c.get("age_days") is not None else medians["age_days"]) / 30]
    if name == "photos":
        return [c["photos"] / 30]
    if name in ("specials", "mgr", "townhome", "reduced", "pets"):
        return [1.0 if c[name] else 0.0]
    if name == "text_len":
        return [math.log1p(c["text_len"])]
    if name.startswith("kw_"):
        return [1.0 if c[name] else 0.0]
    raise KeyError(name)


def design(rows, zips, extras, medians):
    out = []
    for c in rows:
        row = [1.0, math.log(c["sqft"]), c["beds"], (min(c["year_built"], 2026) - 2015) / 10] + [1.0 if c["zip"] == z else 0.0 for z in zips]
        for name in extras:
            row += feature_values(c, name, medians)
        out.append(row)
    return out


def fit(x, y, ridge=1.0):
    k = len(x[0])
    xtx = [[sum(r[i] * r[j] for r in x) + (ridge if i == j and i > 0 else 0) for j in range(k)] for i in range(k)]
    return solve(xtx, [sum(r[i] * yy for r, yy in zip(x, y)) for i in range(k)])


def cv_errors(comps, extras, k=10, seed=3):
    rng = random.Random(seed)
    order = list(range(len(comps)))
    rng.shuffle(order)
    errors = {}
    for j in range(k):
        test_ids = set(order[j::k])
        train = [c for i, c in enumerate(comps) if i not in test_ids]
        test = [(i, comps[i]) for i in sorted(test_ids)]
        medians = {"estimate": statistics.median(c["estimate"] for c in train if c.get("estimate")),
                   "lot": statistics.median(c["lot"] for c in train if c.get("lot")),
                   "baths": statistics.median(c["baths_n"] for c in train if c.get("baths_n")),
                   "age_days": statistics.median(c["age_days"] for c in train if c.get("age_days") is not None)}
        zips = sorted({c["zip"] for c in train})
        w = fit(design(train, zips, extras, medians), [math.log(c["price"]) for c in train])
        pred = [sum(a * b for a, b in zip(w, row)) for row in design([c for _, c in test], zips, extras, medians)]
        for (i, c), p in zip(test, pred):
            errors[i] = abs(math.exp(p - math.log(c["price"])) - 1)
    return [errors[i] for i in range(len(comps))]


def compare(base, other):
    diffs = [a - b for a, b in zip(base, other)]
    mean = statistics.mean(diffs)
    se = statistics.stdev(diffs) / math.sqrt(len(diffs))
    return mean * 100, se * 100


def production_check(comps, k=10, seed=3):
    """Cross-validate the PRODUCTION RentModel (src/rent_model.py) in its option combinations, with band coverage."""
    from src.rent_model import RentModel
    variants = [
        ("plain (size, beds, age, ZIP)", {}, None),
        ("+ nearby rentals (old production)", {}, (0.25, 1.0)),
        ("+ value estimate", {"use_value": True}, None),
        ("+ value + robust fit", {"use_value": True, "robust": True}, None),
        ("+ value + robust + nearby rentals (new)", {"use_value": True, "robust": True, "band_scale": 1.08}, (0.25, 1.0)),
    ]
    rng = random.Random(seed)
    order = list(range(len(comps)))
    rng.shuffle(order)
    print("PRODUCTION MODEL, 10-fold cross-validation (typical = mean absolute error; median = half of homes land closer than this):")
    for name, options, spatial in variants:
        errs, covered = [], 0
        for j in range(k):
            test = [comps[i] for i in order[j::k]]
            train = [comps[i] for n_, i in enumerate(order) if n_ % k != j]
            model = RentModel(train, spatial={"bandwidth_miles": spatial[0], "shrink": spatial[1]} if spatial else None, **options)
            for c in test:
                mid, low, high = model.predict_listing({**c, "property_type": "single_family"})
                errs.append(abs(mid / c["price"] - 1))
                covered += low <= c["price"] <= high
        print(f"  {name:<44} typical {statistics.mean(errs) * 100:5.2f}%   median {statistics.median(errs) * 100:5.2f}%   p25-p75 band covers {covered / len(errs) * 100:3.0f}% (target 50%)")


def main():
    comps = load()
    print(f"{len(comps)} unique rent comps (single-family, townhome and others) with coordinates\n")
    floor, pairs = noise_floor(comps)
    base = cv_errors(comps, [])
    print(f"NOISE FLOOR: {pairs} near-identical pairs; asking-rent noise for one home ~{floor * 100:.1f}% (SD, log)" if floor else f"noise floor: only {pairs} pairs")
    print(f"BASE MODEL (size, bedrooms, age, ZIP): typical held-out error {statistics.mean(base) * 100:.2f}%\n")
    print(f"{'feature added alone':<24}{'error':>8}{'gain':>8}{'  +/- SE':>9}   verdict")
    results = {}
    names = ["value", "baths", "lot", "age_days", "photos", "specials", "mgr", "townhome", "reduced", "pets", "text_len"] + [f"kw_{k}" for k in KEYWORDS]
    for name in names:
        errs = cv_errors(comps, [name])
        gain, se = compare(base, errs)
        results[name] = (gain, se, errs)
        verdict = "HELPS" if gain > 2 * se and gain > 0.15 else ("hurts" if gain < -2 * se else "")
        print(f"{name:<24}{statistics.mean(errs) * 100:>7.2f}%{gain:>+8.2f}{se:>9.2f}   {verdict}")
    chosen, current = [], base
    print("\nGREEDY COMBINATION (add whichever feature gains most, while the gain beats 2 standard errors):")
    candidates = [n for n, (g, s, _) in results.items() if g > 0]
    while candidates:
        trial = {n: cv_errors(comps, chosen + [n]) for n in candidates}
        best = max(trial, key=lambda n: compare(current, trial[n])[0])
        gain, se = compare(current, trial[best])
        if gain <= 2 * se or gain < 0.1:
            break
        chosen.append(best)
        current = trial[best]
        candidates.remove(best)
        print(f"  + {best:<14} error now {statistics.mean(current) * 100:.2f}%  (step gain {gain:+.2f} +/- {se:.2f})")
    print(f"\nfinal feature set: {chosen or 'none'}; error {statistics.mean(base) * 100:.2f}% -> {statistics.mean(current) * 100:.2f}%\n")
    production_check(comps)


if __name__ == "__main__":
    main()
