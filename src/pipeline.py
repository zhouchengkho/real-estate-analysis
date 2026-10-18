import argparse
import csv
import datetime
import json
import os
import re
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.candidates import collapse_clones, collapse_same_plan, extract_detail_facts, parse_rent_comp, parse_sale_listing, screen_listing
from src.env import load_env
from src.financials import score_candidate
from src.realtor_client import get_details, search_listings
from src.report import days_listed, flag_text, write_report
from src.review_facts import build_review_facts
from src.rent_model import RentModel, usable_comps
from src.request_budget import BudgetExceeded, RequestBudget
from src.selection import check_with_real_data

PROJECT_ROOT = Path(__file__).resolve().parents[1]


STOP_TEXT = {
    "bound": "the rest were ruled out: even with the lowest believable tax and no HOA, none could beat the #12 pick",
    "cap": "WARNING: stopped at the call cap, so an unchecked listing might rank higher",
    "exhausted": "every candidate was checked",
}


def build_arg_parser():
    p = argparse.ArgumentParser(description="Search -> screen -> rent-estimate -> score -> detail pass -> shortlist.")
    p.add_argument("--config", default=str(PROJECT_ROOT / "config.json"))
    p.add_argument("--run-name", default="", help="Suffix for the output folder, so experiments don't overwrite the main run")
    p.add_argument("--offline", action="store_true", help="Cache only: stop with a message instead of spending a credit if anything is missing or expired")
    p.add_argument("--refresh", action="store_true", help="Ignore the cache and re-fetch everything (spends credits)")
    p.add_argument("--monthly-request-limit", type=int, default=250)
    return p


class Caller:
    """Budget-guards, reconciles and caches live API calls in cache/<label>.json with a per-kind TTL.

    Sale searches expire daily; rent comps monthly; property details after ~6 months (tax and HOA move slowly).
    """

    def __init__(self, budget, cache_dir, refresh, ttl_days, offline=False):
        self.budget, self.cache_dir, self.refresh, self.ttl_days, self.offline = budget, cache_dir, refresh, ttl_days, offline
        self.live_calls, self.last_credit_info = 0, None
        cache_dir.mkdir(parents=True, exist_ok=True)

    def call(self, kind, label, fn, *args, **kwargs):
        path = self.cache_dir / f"{label}.json"
        fresh = path.exists() and time.time() - path.stat().st_mtime <= self.ttl_days[kind] * 86400
        if fresh and not self.refresh:
            return json.loads(path.read_text())
        if self.offline:
            raise SystemExit(f"--offline: '{label}' is not cached (or has expired), so this run would spend an API credit. Rerun without --offline to allow it.")
        try:
            self.budget.consume(1)
        except BudgetExceeded as exc:
            raise SystemExit(f"Budget guard: {exc}")
        result, credit_info = fn(*args, **kwargs)
        self.budget.reconcile(credit_info)
        self.live_calls, self.last_credit_info = self.live_calls + 1, credit_info or self.last_credit_info
        path.write_text(json.dumps(result))
        print(f"  [live call] {label}: credits remaining {credit_info['remaining'] if credit_info else '?'}")
        return result


def slug(text):
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def fetch_sale_listings(caller, api_key, cfg):
    f = cfg["filters"]
    max_year = f.get("max_year_built")
    year_range = f"min:{f['min_year_built']}" + (f",max:{max_year}" if max_year else "")
    year_label = f"{f['min_year_built']}_{max_year}" if max_year else f"{f['min_year_built']}_up"
    listings = {}
    for city in cfg["cities"]:
        for page in range(1, f["max_pages_per_city"] + 1):
            raw = caller.call(
                "sale", f"sale_{f['max_price']}_y{year_label}_{slug(city)}_p{page}", search_listings, api_key, city,
                search_type="For_Sale", page=page, propertyType=f["property_types"],
                priceRange=f"max:{f['max_price']}", yearBuiltRange=year_range, pending="false",
            )
            for r in raw.get("searchResults", []):
                listing = parse_sale_listing(r)
                listings[listing["property_id"]] = listing
            if not raw.get("nextPage"):
                break
    return list(listings.values())


def fetch_rent_comps(caller, api_key, cfg):
    """Rent comps for the cities with enough candidates; every other city falls back to the pooled comps."""
    rent = cfg["rent"]
    comps = {}
    for city in rent["fetch_cities"]:
        raw = caller.call(
            "rent", f"rent_y{cfg['filters']['min_year_built']}_{slug(city)}", search_listings, api_key, city,
            search_type="For_Rent", propertyType=rent["property_types"],
            daysOnMarketMax=rent["max_days_on_market"], yearBuiltRange=f"min:{cfg['filters']['min_year_built']}",
        )
        comps[city] = usable_comps([parse_rent_comp(r) for r in raw.get("searchResults", [])])
    return comps


def score_with_stress(listing, rents, cfg, tax_rate_pct, hoa_monthly):
    """`rents` is the model's (median, p25, p75). Worst case = 25th-percentile rent plus higher vacancy."""
    a = {**cfg["assumptions"], "property_tax_rate_pct": tax_rate_pct}
    rent, rent_low, rent_high = rents
    scored = score_candidate({**listing, "hoa_monthly": hoa_monthly}, monthly_rent=rent, assumptions=a)
    s = cfg["stress"]
    stress_assumptions = {**a, "vacancy_rate_pct": s["vacancy_rate_pct"]}
    stress = score_candidate({**listing, "hoa_monthly": hoa_monthly}, monthly_rent=rent_low, assumptions=stress_assumptions)
    return {**scored, "stress_cash_flow": stress["monthly_cash_flow"], "hoa_monthly": hoa_monthly, "tax_rate_pct": tax_rate_pct,
            "rent_low": round(rent_low), "rent_high": round(rent_high)}


def write_csv(path, rows, fields):
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def main():
    args = build_arg_parser().parse_args()
    cfg = json.loads(Path(args.config).read_text())
    load_env(str(PROJECT_ROOT / ".env"))
    api_key = os.environ.get("REALTYAPI_API_KEY")
    if not api_key:
        print("REALTYAPI_API_KEY not set", file=sys.stderr)
        return 1

    run_dir = PROJECT_ROOT / "runs" / (datetime.date.today().isoformat() + (f"-{args.run_name}" if args.run_name else ""))
    run_dir.mkdir(parents=True, exist_ok=True)
    budget = RequestBudget(PROJECT_ROOT / ".request_budget.json", args.monthly_request_limit)
    caller = Caller(budget, PROJECT_ROOT / "cache", args.refresh, cfg["cache_ttl_days"], offline=args.offline)
    a, f = cfg["assumptions"], cfg["filters"]

    print("Fetching for-sale listings...")
    listings = fetch_sale_listings(caller, api_key, cfg)
    print("Fetching rent comps...")
    comps_by_city = fetch_rent_comps(caller, api_key, cfg)
    pooled_comps = [c for comps in comps_by_city.values() for c in comps]

    allowed_cities = {c.split(",")[0].strip().lower() for c in cfg["cities"]}
    deduped = {(l["address"], l["zip"]): l for l in listings}  # one address can appear under several property_ids
    kept, screened_out = [], []
    for listing in deduped.values():
        reason = screen_listing(
            listing, max_price=f["max_price"], min_year_built=f["min_year_built"], max_year_built=f.get("max_year_built"),
            exclude_patterns=cfg["exclude_description_patterns"], min_beds=f["min_beds"], allowed_cities=allowed_cities,
        )
        (screened_out if reason else kept).append({**listing, "excluded_reason": reason})

    # Preliminary pass: guessed per-city tax and default HOA. Each listing also gets a best-case cushion (lowest tax we would
    # believe, no HOA), which bounds how much real data could help it and decides who gets checked.
    rules = cfg["tax_actual_rules"]
    model = RentModel(pooled_comps)
    prelim = []
    for listing in kept:
        rents = model.predict_listing(listing)
        city_tax = a["property_tax_rate_pct_by_city"].get(listing["city"], a["property_tax_rate_pct"])
        best_tax = min(city_tax, rules["min_credible_rate_pct"]) if listing["year_built"] <= rules["max_year_built"] else city_tax
        best_case = score_with_stress(listing, rents, cfg, best_tax, 0)["rent_cushion_pct"]
        prelim.append({**listing, **score_with_stress(listing, rents, cfg, city_tax, a["hoa_default_monthly"]),
                       "rent_method": f"regression(n={model.n})", "best_case_cushion": best_case})
    prelim = collapse_clones(prelim)
    prelim.sort(key=lambda c: c["rent_cushion_pct"], reverse=True)

    def get_facts(p):
        return extract_detail_facts(caller.call("details", f"details_{p['property_id']}", get_details, api_key, p["property_id"]))

    def rescore(p, facts):
        city_tax = a["property_tax_rate_pct_by_city"].get(p["city"], a["property_tax_rate_pct"])
        use_actual = bool(facts["tax_rate_pct"]) and facts["tax_rate_pct"] >= rules["min_credible_rate_pct"] and p["year_built"] <= rules["max_year_built"]
        hoa_known = facts["hoa_monthly"] is not None
        scored = score_with_stress(p, (p["estimated_monthly_rent"], p["rent_low"], p["rent_high"]), cfg, facts["tax_rate_pct"] if use_actual else city_tax,
                                   facts["hoa_monthly"] if hoa_known else a["hoa_default_monthly"])
        gap = None if p["is_new_construction"] or not p["realtor_estimate"] else round((p["realtor_estimate"] / p["price"] - 1) * 100, 1)
        return {**p, **scored, "tax_source": "actual" if use_actual else "city assumption",
                "hoa_source": "actual" if hoa_known else "assumed", "estimate_gap_pct": gap,
                "days_listed": days_listed(p["list_date"])}

    dc = cfg["detail_check"]
    final, stop_reason = check_with_real_data(prelim, shortlist_size=cfg["shortlist_size"], min_checked=dc["min"], max_checked=dc["max"],
                                              get_facts=get_facts, rescore=rescore)
    final.sort(key=lambda c: c["rent_cushion_pct"], reverse=True)
    shortlist = collapse_same_plan(final)[: cfg["shortlist_size"]]

    cols = ["property_id", "address", "city", "zip", "county", "price", "sqft", "beds", "baths", "year_built", "estimated_monthly_rent", "rent_low", "rent_high", "breakeven_price", "discount_needed_pct",
            "breakeven_rent", "rent_cushion_pct", "monthly_cash_flow", "stress_cash_flow", "cap_rate_pct", "hoa_monthly", "hoa_source",
            "tax_rate_pct", "tax_source", "rent_method", "clone_count", "price_reduced_amount", "list_date", "is_new_construction", "mud_pid_mentioned",
            "tenant_occupied", "has_specials", "incentives_mentioned", "address_city", "estimate_gap_pct", "url"]
    write_csv(run_dir / "candidates_scored.csv", final, cols)
    write_csv(run_dir / "screened_out.csv", screened_out, ["address", "city", "price", "property_type", "year_built", "excluded_reason", "url"])
    (run_dir / "shortlist.json").write_text(json.dumps(shortlist, indent=2))
    write_csv(run_dir / "listings_snapshot.csv", prelim, ["property_id", "address", "city", "zip", "price", "price_reduced_amount", "list_date",
                                                          "sqft", "beds", "year_built", "estimated_monthly_rent", "rent_cushion_pct", "breakeven_price", "url"])
    funnel = (f"{len(deduped)} unique listings, {len(kept)} passed screening, {len(prelim)} after collapsing identical builder homes, "
              f"{len(final)} checked against real tax/HOA ({STOP_TEXT[stop_reason]})")
    (run_dir / "run_config.json").write_text(json.dumps({"run_at": datetime.datetime.now().isoformat(timespec="seconds"), "funnel": funnel, **cfg}, indent=2))
    write_report(run_dir / "report.md", shortlist, funnel, cfg)
    (run_dir / "review_facts.md").write_text(build_review_facts(shortlist, cfg))

    credits = (f"{caller.last_credit_info['remaining']}/{caller.last_credit_info['limit']} credits remaining (vendor-reported)"
               if caller.last_credit_info else "all responses came from the cache")
    print(f"\nAPI credits: {caller.live_calls} live calls this run; {credits}")
    print(f"\n{funnel}")
    print("Screened out by reason:", dict(Counter(s["excluded_reason"] for s in screened_out).most_common()))
    print(f"\n{'ADDRESS':<24} {'CITY':<9} {'PRICE':>8} {'SQFT':>5} {'RENT':>6} {'B/E':>6} {'CUSH':>6} {'CF':>6} {'STRESS':>7} {'HOA':>4}  FLAGS")
    for c in shortlist:
        print(f"{c['address'][:24]:<24} {c['city'][:9]:<9} {c['price']:>8,.0f} {c['sqft']:>5,.0f} {c['estimated_monthly_rent']:>6,.0f} "
              f"{c['breakeven_rent']:>6,.0f} {c['rent_cushion_pct']:>+5.1f}% {c['monthly_cash_flow']:>6,.0f} {c['stress_cash_flow']:>7,.0f} {c['hoa_monthly']:>4.0f}  {flag_text(c)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
