"""Can rent estimates get more accurate? Two experiments on cached rent comps (no API credits).

1. Spatial pockets: after the base model (size, bedrooms, age, ZIP), predict each home's leftover error from the leftover errors of
   rentals physically near it (Gaussian-weighted, shrunk toward zero when few neighbours). Tuned and scored with 10-fold CV.
2. Learning curve: held-out error versus training-set size, to estimate what fetching more comps (1 credit per 200) would buy.

Run: python3 -I tools/eval_rent_spatial.py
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

from src.candidates import parse_rent_comp
from src.location import miles_between
from src.rent_model import RentModel, usable_comps


def load():
    comps = []
    for path in glob.glob(str(ROOT / "cache" / "rent_y2011_*.json")):
        comps += [c for c in usable_comps([parse_rent_comp(r) for r in json.load(open(path))["searchResults"]]) if c.get("lat") and c.get("year_built") and c.get("zip")]
    return comps


def log_pred(model, c):
    return math.log(model.predict(c["beds"], c["sqft"], c["year_built"], c["zip"])[0])


def spatial_adjustment(train, residuals, target, bandwidth, shrink):
    num = den = 0.0
    for c, r in zip(train, residuals):
        d = miles_between(target["lat"], target["lon"], c["lat"], c["lon"])
        if d < 3 * bandwidth:
            w = math.exp(-d * d / (2 * bandwidth * bandwidth))
            num += w * r
            den += w
    return num / (den + shrink)


def folds(comps, k=10):
    rng = random.Random(3)
    order = list(range(len(comps)))
    rng.shuffle(order)
    return [[comps[i] for i in order[j::k]] for j in range(k)]


def cv(comps, bandwidth=None, shrink=2.0, k=10):
    parts = folds(comps, k)
    errors = []
    for j in range(k):
        test = parts[j]
        train = [c for i, p in enumerate(parts) if i != j for c in p]
        model = RentModel(train)
        residuals = [math.log(c["price"]) - log_pred(model, c) for c in train] if bandwidth else None
        for c in test:
            pred = log_pred(model, c) + (spatial_adjustment(train, residuals, c, bandwidth, shrink) if bandwidth else 0)
            errors.append(abs(math.exp(pred - math.log(c["price"])) - 1))
    return statistics.mean(errors) * 100


def learning_curve(comps, sizes, repeats=3):
    rng = random.Random(11)
    out = {}
    for n in sizes:
        scores = []
        for _ in range(repeats):
            order = list(range(len(comps)))
            rng.shuffle(order)
            test = [comps[i] for i in order[:150]]
            train = [comps[i] for i in order[150:150 + n]]
            model = RentModel(train)
            scores.append(statistics.mean(abs(math.exp(log_pred(model, c) - math.log(c["price"])) - 1) for c in test) * 100)
        out[n] = statistics.mean(scores)
    return out


def main():
    comps = load()
    print(f"{len(comps)} rent comps with coordinates\n")
    base = cv(comps)
    print(f"base model (size, beds, age, ZIP): 10-fold CV error {base:.2f}%\n")
    print("Spatial pockets: add the nearby rentals' leftover error (bandwidth in miles, shrink = prior weight)")
    best = (base, None)
    for h in (0.25, 0.5, 1.0, 2.0):
        row = []
        for shrink in (1.0, 3.0, 8.0):
            e = cv(comps, h, shrink)
            row.append(f"shrink {shrink:>3g}: {e:.2f}%")
            if e < best[0]:
                best = (e, (h, shrink))
        print(f"  bandwidth {h:>4} mi   " + "   ".join(row))
    print(f"\nbest spatial setting: {best[1]} -> {best[0]:.2f}% (base {base:.2f}%, gain {base - best[0]:+.2f} points)\n")
    print("Learning curve (held-out error vs number of training comps):")
    lc = learning_curve(comps, [100, 200, 300, 400, 500])
    for n, e in lc.items():
        print(f"  n = {n:>4}: {e:.2f}%")
    ns, es = list(lc), list(lc.values())
    # fit error = a + b / sqrt(n) by least squares on 1/sqrt(n)
    xs = [1 / math.sqrt(n) for n in ns]
    mx, me = statistics.mean(xs), statistics.mean(es)
    b = sum((x - mx) * (e - me) for x, e in zip(xs, es)) / sum((x - mx) ** 2 for x in xs)
    a = me - b * mx
    for n in (668, 1000, 1500, 3000):
        print(f"  extrapolated error at n = {n:>4}: {a + b / math.sqrt(n):.2f}%")
    print(f"  floor as n -> infinity: {a:.2f}%  (the error no amount of extra comps of this kind removes)")


if __name__ == "__main__":
    main()
