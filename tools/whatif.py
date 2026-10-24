"""What would it take for homes to cash-flow? Rescores every candidate in a run under different assumptions (no API credits).

Uses runs/<date>/listings_snapshot.csv (the screened homes with their modelled rent, tax and HOA) and the assumptions saved in that run's
run_config.json. Rents are the model's estimates, so rent scenarios (+5%, +10%) show what an under-estimate or a better lease would do.

Run: python3 -I tools/whatif.py [runs/<date>]      (default: the most recent run that has a snapshot)
"""
import copy
import csv
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.financials import monthly_mortgage_payment, score_candidate


def load(run_dir):
    run_dir = Path(run_dir)
    cfg = json.loads((run_dir / "run_config.json").read_text())
    rows = []
    with (run_dir / "listings_snapshot.csv").open() as f:
        for r in csv.DictReader(f):
            rows.append({"address": r["address"], "city": r["city"], "neighborhood": r["neighborhood"], "price": float(r["price"]),
                         "rent": float(r["estimated_monthly_rent"]), "tax_rate_pct": float(r["tax_rate_pct"]), "hoa_monthly": float(r["hoa_monthly"] or 0),
                         "year_built": int(float(r["year_built"]))})
    return rows, cfg["assumptions"]


def rescore(rows, assumptions, *, rent_factor=1.0, price_factor=1.0):
    out = []
    for r in rows:
        home = {"price": r["price"] * price_factor, "hoa_monthly": r["hoa_monthly"], "year_built": r["year_built"]}
        scored = score_candidate(home, monthly_rent=r["rent"] * rent_factor, assumptions={**assumptions, "property_tax_rate_pct": r["tax_rate_pct"]})
        out.append({**r, **scored})
    return out


def summarize(scored):
    positive = [s for s in scored if s["monthly_cash_flow"] > 0]
    return {
        "homes": len(positive),
        "neighborhoods": len({s["neighborhood"] for s in positive}),
        "best_coc": max(s["cash_on_cash_pct"] for s in scored),
        "median_coc": statistics.median(s["cash_on_cash_pct"] for s in scored),
        "median_cf": statistics.median(s["monthly_cash_flow"] for s in scored),
    }


def scenarios(base):
    def with_(**changes):
        a = copy.deepcopy(base)
        a.update(changes)
        return a

    return [
        ("as modelled (the report)", base, {}),
        ("interest rate 7.0%", with_(interest_rate_pct=7.0), {}),
        ("interest rate 6.5%", with_(interest_rate_pct=6.5), {}),
        ("interest rate 6.0%", with_(interest_rate_pct=6.0), {}),
        ("down payment 20%", with_(down_payment_pct=20.0), {}),
        ("down payment 35%", with_(down_payment_pct=35.0), {}),
        ("insurance 0.99% of price (Realtor's estimate)", with_(home_insurance={"type": "percent", "value": 0.99}), {}),
        ("insurance 0.4% of price", with_(home_insurance={"type": "percent", "value": 0.4}), {}),
        ("self-managed (no $120 fee)", with_(management_fee={"type": "flat", "value": 0}), {}),
        ("maintenance a flat 5% of rent", with_(maintenance_by_age=None, maintenance_rate_pct=5.0), {}),
        ("vacancy 3%", with_(vacancy_rate_pct=3.0), {}),
        ("rent 5% higher than modelled", base, {"rent_factor": 1.05}),
        ("rent 10% higher than modelled", base, {"rent_factor": 1.10}),
        ("negotiate 5% off list", base, {"price_factor": 0.95}),
        ("negotiate 10% off list", base, {"price_factor": 0.90}),
        ("negotiate 15% off list", base, {"price_factor": 0.85}),
        ("rate 6.5% + 10% off list", with_(interest_rate_pct=6.5), {"price_factor": 0.90}),
        ("rate 6.5% + 10% off + self-managed", with_(interest_rate_pct=6.5, management_fee={"type": "flat", "value": 0}), {"price_factor": 0.90}),
    ]


def breakeven_cap_rate(a):
    """Net-operating-income yield a home must earn for cash flow to be zero: the annual mortgage payment as a share of price."""
    constant = monthly_mortgage_payment(1.0, a["interest_rate_pct"], a["loan_term_years"]) * 12
    return (1 - a["down_payment_pct"] / 100) * constant * 100


def main(run_dir=None):
    if run_dir is None:
        candidates = sorted(p for p in (ROOT / "runs").iterdir() if (p / "listings_snapshot.csv").exists() and (p / "run_config.json").exists()
                            and "pre2011" not in p.name)
        run_dir = candidates[-1]
    rows, base = load(run_dir)
    scored = rescore(rows, base)
    print(f"{run_dir}: {len(rows)} screened homes in {len({r['neighborhood'] for r in rows})} neighborhoods\n")
    print(f"WHY SO FEW: at {base['interest_rate_pct']}% and {base['down_payment_pct']:.0f}% down, a home needs a net yield (cap rate) above {breakeven_cap_rate(base):.1f}% to break even.")
    caps = sorted(s["cap_rate_pct"] for s in scored)
    print(f"cap rates of these homes: median {statistics.median(caps):.1f}%, 90th percentile {caps[9 * len(caps) // 10]:.1f}%, best {caps[-1]:.1f}%; "
          f"{sum(1 for c in caps if c > breakeven_cap_rate(base))} of {len(caps)} clear the bar\n")
    by_city = defaultdict(list)
    for s in scored:
        by_city[s["city"]].append(s)
    print(f"{'city':<12}{'homes':>6}{'median price':>14}{'rent/price':>12}{'median cap':>11}{'cash-flowing':>13}")
    for city, v in sorted(by_city.items(), key=lambda kv: -len(kv[1])):
        print(f"{city:<12}{len(v):>6}{statistics.median(s['price'] for s in v):>14,.0f}{statistics.median(s['rent'] / s['price'] * 100 for s in v):>11.2f}%"
              f"{statistics.median(s['cap_rate_pct'] for s in v):>10.1f}%{sum(1 for s in v if s['monthly_cash_flow'] > 0):>13}")
    print(f"\n{'scenario (everything else as modelled)':<40}{'cash-flowing homes':>20}{'neighborhoods':>15}{'best CoC':>10}{'median CoC':>12}{'median $/mo':>12}")
    for name, assumptions, kwargs in scenarios(base):
        s = summarize(rescore(rows, assumptions, **kwargs))
        print(f"{name:<40}{s['homes']:>20}{s['neighborhoods']:>15}{s['best_coc']:>+9.1f}%{s['median_coc']:>+11.1f}%{s['median_cf']:>+12,.0f}")
    needed = sorted(max(s["discount_needed_pct"], 0) for s in scored)
    print(f"\ndiscount from list needed to break even: median {statistics.median(needed):.0f}%, "
          f"{sum(1 for d in needed if d <= 10) / len(needed) * 100:.0f}% of homes need 10% or less, {sum(1 for d in needed if d <= 5) / len(needed) * 100:.0f}% need 5% or less")


if __name__ == "__main__":
    main(*sys.argv[1:2])
