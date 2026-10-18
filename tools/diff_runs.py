"""Show what changed between two runs: new listings, delisted listings, price changes.

Run: python3 -I tools/diff_runs.py runs/2026-10-18 runs/2026-10-25
"""
import csv
import sys
from pathlib import Path


def load(run_dir):
    with (Path(run_dir) / "listings_snapshot.csv").open() as f:
        return {row["property_id"]: row for row in csv.DictReader(f)}


def diff(old, new):
    added = [new[k] for k in new.keys() - old.keys()]
    removed = [old[k] for k in old.keys() - new.keys()]
    repriced = [(old[k], new[k]) for k in old.keys() & new.keys() if float(old[k]["price"]) != float(new[k]["price"])]
    return added, removed, repriced


def main(old_dir, new_dir):
    added, removed, repriced = diff(load(old_dir), load(new_dir))
    print(f"{len(added)} new, {len(removed)} gone (sold, pending or filtered), {len(repriced)} repriced")
    for row in sorted(added, key=lambda r: -float(r["rent_cushion_pct"]))[:10]:
        print(f"  NEW   {row['address']}, {row['city']} ${float(row['price']):,.0f}  cushion {row['rent_cushion_pct']}%")
    for old, new in sorted(repriced, key=lambda p: float(p[1]["price"]) - float(p[0]["price"]))[:10]:
        print(f"  PRICE {new['address']}, {new['city']} ${float(old['price']):,.0f} -> ${float(new['price']):,.0f}  cushion {new['rent_cushion_pct']}%")


if __name__ == "__main__":
    main(*sys.argv[1:3])
