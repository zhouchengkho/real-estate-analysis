"""Is there usable evidence that vacancy varies by location? Two tests, no API credits (needs tools/fetch_acs.py run once).

1. Census ACS tract rental vacancy: how much of the spread between tracts is just sampling error?
2. Single-family rental listing age by ZIP: is the difference between ZIPs real? (split-half reliability: do two random halves of a ZIP's
   rentals agree on which ZIPs sit longer?)
Also prints the corridor-wide days rentals have been listed, which sets the vacancy LEVEL together with how long tenants stay.

Run: python3 -I tools/eval_vacancy.py
"""
import collections
import datetime
import glob
import json
import math
import random
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.candidates import parse_rent_comp, parse_sale_listing

TODAY = datetime.date.today()


def rental_rate(t):
    v, r = t["vacant_for_rent"], t["renter_occupied"]
    if v is None or r is None or v + r <= 0:
        return None, None
    n = v + r
    sv, sr = (t["vacant_for_rent_moe"] or 0) / 1.645, (t["renter_occupied_moe"] or 0) / 1.645
    return v / n * 100, math.sqrt((sv * r / n**2) ** 2 + (sr * v / n**2) ** 2) * 100


def census_test():
    acs = json.loads((ROOT / "cache" / "acs_tracts.json").read_text())
    lookup = json.loads((ROOT / "cache" / "tract_lookup.json").read_text())
    tracts = set()
    for path in glob.glob(str(ROOT / "cache" / "sale_500000_y2011_up_*.json")):
        for r in json.load(open(path))["searchResults"]:
            l = parse_sale_listing(r)
            if l["lat"]:
                tracts.add(lookup.get(f"{round(l['lat'], 4)},{round(l['lon'], 4)}"))
    rows = [rental_rate(acs[g]) for g in tracts if g in acs]
    rows = [(p, se) for p, se in rows if p is not None]
    ps, ses = [r[0] for r in rows], [r[1] for r in rows]
    noise = statistics.mean(s * s for s in ses)
    true_sd = math.sqrt(max(statistics.pvariance(ps) - noise, 0.0))
    print(f"CENSUS: {len(rows)} corridor tracts. Rental vacancy median {statistics.median(ps):.1f}%, mean {statistics.mean(ps):.1f}%.")
    print(f"  spread between tracts (SD) {statistics.pstdev(ps):.1f} points; typical sampling error {statistics.median(ses):.1f} points; "
          f"spread left after removing sampling noise {true_sd:.1f} points")
    print(f"  verdict: {'USABLE' if true_sd > 2 else 'NOT usable: the tract-to-tract differences are mostly measurement noise'}\n")


def listing_age_test(trials=200):
    seen, recs = set(), []
    for path in sorted(glob.glob(str(ROOT / "cache" / "rent_y2011_*.json"))) + sorted(glob.glob(str(ROOT / "cache" / "rentlocal_*.json"))):
        for r in json.load(open(path))["searchResults"]:
            if r["property_id"] in seen or r.get("property_type") not in ("single_family", "townhomes") or not r.get("list_date"):
                continue
            seen.add(r["property_id"])
            c = parse_rent_comp(r)
            if c.get("zip"):
                recs.append((c["zip"], (TODAY - datetime.date.fromisoformat(r["list_date"][:10])).days))
    ages = [a for _, a in recs]
    print(f"LISTING AGE: {len(recs)} single-family/townhome rentals (ages capped at 90 days by the search filter): "
          f"mean {statistics.mean(ages):.0f} days, median {statistics.median(ages):.0f}")
    groups = collections.defaultdict(list)
    for z, a in recs:
        groups[z].append(a)
    groups = {z: v for z, v in groups.items() if len(v) >= 15}
    rng, rs = random.Random(5), []
    for _ in range(trials):
        a, b = [], []
        for v in groups.values():
            v = v[:]
            rng.shuffle(v)
            h = len(v) // 2
            a.append(statistics.mean(v[:h]))
            b.append(statistics.mean(v[h:2 * h]))
        ma, mb = statistics.mean(a), statistics.mean(b)
        den = math.sqrt(sum((x - ma) ** 2 for x in a) * sum((y - mb) ** 2 for y in b))
        rs.append(sum((x - ma) * (y - mb) for x, y in zip(a, b)) / den if den else 0)
    r = statistics.mean(rs)
    reliability = 2 * r / (1 + r)
    print(f"  {len(groups)} ZIPs with >=15 rentals; split-half reliability of ZIP-level listing age ~{reliability:.2f} (1.0 = real differences, 0 = noise)")
    print(f"  verdict: {'USABLE' if reliability > 0.6 else 'NOT usable: ZIP-to-ZIP differences in days listed are noise'}\n")
    mean_days = statistics.mean(ages)
    print("VACANCY LEVEL from days listed and tenancy (vacancy = days vacant per turnover / (tenancy days + days vacant)):")
    for months in (12, 18, 24):
        for extra in (0, 14):
            days = mean_days + extra
            print(f"  tenancy {months:>2} months, {days:.0f} days vacant per turnover ({'listed time' if not extra else 'listed time + ~2 weeks turnover prep'}): "
                  f"{days / (months * 30.4 + days) * 100:.1f}%")


if __name__ == "__main__":
    census_test()
    listing_age_test()
