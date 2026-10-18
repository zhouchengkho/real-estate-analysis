import argparse
import csv
import datetime
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.candidates import filter_candidates, parse_listing, rank_by_price_per_sqft
from src.env import load_env
from src.realtyapi_client import RealtyAPIError, search_listings
from src.request_budget import BudgetExceeded, RequestBudget

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def build_arg_parser():
    p = argparse.ArgumentParser(description="Pull and rank candidate investment properties via RealtyAPI (Redfin).")
    p.add_argument("--location", default="Dallas, TX", help="City/ZIP/neighborhood to search")
    p.add_argument("--max-price", type=int, default=500_000)
    p.add_argument("--min-year-built", type=int, default=2011, help="Built after 2010 => 2011+")
    p.add_argument("--home-type", default="House,Townhouse,Condo,Multi family", help="Comma-separated, excludes Land by default")
    p.add_argument("--top-n", type=int, default=200)
    p.add_argument("--result-count", type=int, default=1000, help="Raw results to pull from the API before local filtering (max 1000)")
    p.add_argument("--descending", action="store_true", help="Rank highest price/sqft first instead of lowest (best value) first")
    p.add_argument("--monthly-request-limit", type=int, default=250, help="Local cap on API calls per month; self-corrects to the real value via response headers")
    p.add_argument("--output", default=None, help="Defaults to runs/<today>/candidates.csv so history is kept")
    return p


def main():
    args = build_arg_parser().parse_args()

    load_env(str(PROJECT_ROOT / ".env"))
    api_key = os.environ.get("REALTYAPI_API_KEY")
    if not api_key:
        print("REALTYAPI_API_KEY not set (check your .env file)", file=sys.stderr)
        return 1

    budget = RequestBudget(PROJECT_ROOT / ".request_budget.json", args.monthly_request_limit)
    try:
        budget.consume(1)
    except BudgetExceeded as exc:
        print(f"Budget guard: {exc}", file=sys.stderr)
        return 1

    try:
        raw, credit_info = search_listings(
            api_key,
            args.location,
            max_price=args.max_price,
            min_year_built=args.min_year_built,
            home_type=args.home_type,
            result_count=args.result_count,
        )
    except RealtyAPIError as exc:
        print(f"API error: {exc}", file=sys.stderr)
        return 1

    budget.reconcile(credit_info)

    results = raw.get("searchResults", [])
    parsed = [parse_listing(r) for r in results]
    filtered = filter_candidates(parsed, max_price=args.max_price, min_year_built=args.min_year_built)
    ranked = rank_by_price_per_sqft(filtered, top_n=args.top_n, descending=args.descending)

    run_date = datetime.date.today().isoformat()
    run_dir = PROJECT_ROOT / "runs" / run_date
    out_path = Path(args.output) if args.output else run_dir / "candidates.csv"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "property_id", "listing_id", "address", "city", "state", "zip", "price", "sqft",
        "price_per_sqft", "year_built", "beds", "baths", "property_type", "days_on_market", "url",
    ]
    with out_path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in ranked:
            writer.writerow({k: row.get(k) for k in fieldnames})

    config_path = out_path.parent / "run_config.json"
    config_path.write_text(json.dumps({
        "run_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "location": args.location,
        "max_price": args.max_price,
        "min_year_built": args.min_year_built,
        "home_type": args.home_type,
        "top_n": args.top_n,
        "result_count": args.result_count,
        "descending": args.descending,
        "raw_listings_fetched": len(results),
        "listings_after_filters": len(filtered),
        "candidates_kept": len(ranked),
    }, indent=2))

    print(f"Fetched {len(results)} raw listings, {len(filtered)} passed filters, kept top {len(ranked)}.")
    if credit_info:
        used = credit_info["limit"] - credit_info["remaining"]
        print(f"RealtyAPI credits used this month (per vendor): {used}/{credit_info['limit']}")
    else:
        print(f"Requests used this month (local count, vendor didn't report credits): {args.monthly_request_limit - budget.remaining()}/{args.monthly_request_limit}")
    print(f"Wrote {out_path}")
    print()
    print(f"{'ADDRESS':<28} {'PRICE':>9} {'SQFT':>6} {'$/SQFT':>7} {'YR':>5} {'TYPE'}")
    for row in ranked[:10]:
        print(
            f"{(row['address'] or '')[:28]:<28} {row['price']:>9,.0f} {row['sqft']:>6,.0f} "
            f"{row['price_per_sqft']:>7,.2f} {row['year_built']:>5} {row['property_type']}"
        )

    return 0


if __name__ == "__main__":
    sys.exit(main())
