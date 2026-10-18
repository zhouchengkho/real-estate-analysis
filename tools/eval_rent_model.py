"""Leave-one-out comparison of rent estimators on cached rent comps (costs no API credits).

Run: python3 -I tools/eval_rent_model.py
"""
import glob
import json
import math
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.candidates import parse_rent_comp
from src.rent_model import RentModel, estimate_rent, solve, usable_comps


def load_comps():
    by_city = {}
    for path in sorted(glob.glob(str(Path(__file__).resolve().parents[1] / "cache" / "rent_v2_*.json"))):
        city = Path(path).stem.replace("rent_v2_", "")
        comps = usable_comps([parse_rent_comp(r) for r in json.load(open(path))["searchResults"]])
        by_city[city] = [c for c in comps if c.get("year_built") and c.get("zip")]
    return by_city


def features(c, zips, extra=False):
    base = [1.0, math.log(c["sqft"]), c["beds"], (c["year_built"] - 2015) / 10]
    if extra:
        base += [c.get("baths") or c["beds"] * 0.7, 1.0 if c.get("property_type") == "townhomes" else 0.0]
    return base + [1.0 if c["zip"] == z else 0.0 for z in zips]


def fit_predict_log_linear(train, target, ridge=1.0, extra=False):
    zips = sorted({c["zip"] for c in train})
    x = [features(c, zips, extra) for c in train]
    y = [math.log(c["price"]) for c in train]
    k = len(x[0])
    xtx = [[sum(row[i] * row[j] for row in x) + (ridge if i == j and i > 0 else 0) for j in range(k)] for i in range(k)]
    xty = [sum(row[i] * yy for row, yy in zip(x, y)) for i in range(k)]
    w = solve(xtx, xty)
    return math.exp(sum(wi * fi for wi, fi in zip(w, features(target, zips, extra))))


def knn_predict(train, target, k=8, w_beds=0.25, w_zip=0.15, w_year=0.05):
    def dist(c):
        return (abs(math.log(c["sqft"] / target["sqft"])) + w_beds * abs(c["beds"] - target["beds"])
                + (0 if c["zip"] == target["zip"] else w_zip) + w_year * abs(c["year_built"] - target["year_built"]) / 1)
    nearest = sorted(train, key=dist)[:k]
    return statistics.median(c["price"] for c in nearest)


def report(name, errors):
    pct = [abs(e) for e in errors]
    print(f"{name:<34} n={len(errors):<4} MAPE {statistics.mean(pct)*100:5.1f}%  median APE {statistics.median(pct)*100:5.1f}%  "
          f"bias {statistics.mean(errors)*100:+5.1f}%  p90 APE {sorted(pct)[int(len(pct)*0.9)]*100:5.1f}%")


def main():
    by_city = load_comps()
    pooled = [c for comps in by_city.values() for c in comps]
    results = {"current (city comps)": [], "current (pooled comps)": [], "log-linear + zip + year (pooled)": [], "kNN k=8 (pooled)": [], "log-linear + baths + townhome": [], "log-linear extra, ridge=5": []}
    for city, comps in by_city.items():
        for target in comps:
            actual = target["price"]
            others_city = [c for c in comps if c is not target]
            others_pool = [c for c in pooled if c is not target]
            rent, _, _ = estimate_rent(target["beds"], target["sqft"], others_city)
            if rent is not None:
                results["current (city comps)"].append((rent - actual) / actual)
            rent, _, _ = estimate_rent(target["beds"], target["sqft"], others_pool)
            if rent is not None:
                results["current (pooled comps)"].append((rent - actual) / actual)
            results["log-linear + zip + year (pooled)"].append((fit_predict_log_linear(others_pool, target) - actual) / actual)
            results["kNN k=8 (pooled)"].append((knn_predict(others_pool, target) - actual) / actual)
            results["log-linear + baths + townhome"].append((fit_predict_log_linear(others_pool, target, extra=True) - actual) / actual)
            results["log-linear extra, ridge=5"].append((fit_predict_log_linear(others_pool, target, ridge=5.0, extra=True) - actual) / actual)
    for name, errors in results.items():
        report(name, errors)


if __name__ == "__main__":
    main()
