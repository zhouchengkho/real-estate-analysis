import argparse
import csv
import datetime
import json
import math
import os
import re
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.candidates import (extract_detail_facts, impute_duplex_sqft, implausibly_cheap, parse_rent_comp, parse_sale_listing, rent_model_input, screen_listing,
                            tax_rate_from_facts, unit_count)
from src.env import load_env
from src.financials import score_candidate
from src.geo import apply_geo, lookup_places
from src.location import extract_location_facts, greedy_clusters, location_features, miles_between
from src.neighborhoods import group_neighborhoods, neighbor_summary
from src.tax import assumed_tax_rate, detail_points, observed_district_rates
from src.realtor_client import get_details, search_by_coordinates, search_listings
from src.explorer import render_explorer
from src.report import days_listed, flag_text, write_report
from src.review_facts import build_review_facts
from src.rent_model import RentModel, usable_comps
from src.request_budget import BudgetExceeded, RequestBudget
from src.selection import check_with_real_data, top_with_city_cap

PROJECT_ROOT = Path(__file__).resolve().parents[1]
LOCAL_LABEL = re.compile(r"rentlocal_(-?\d+\.\d+)_(-?\d+\.\d+)_[\d.]+$")


STOP_TEXT = {
    "bound": "the rest were ruled out: even with the lowest believable tax and no HOA, none could beat the #12 pick",
    "cap": "WARNING: stopped at the call cap, so an unchecked listing might rank higher",
    "exhausted": "every candidate was checked",
}


OWN_ASK_WEIGHT = 0.6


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

    def fresh_labels(self, prefix, kind):
        """Labels of cached responses starting with `prefix` that are still inside the `kind` lifetime."""
        limit = time.time() - self.ttl_days[kind] * 86400
        return sorted(p.stem for p in self.cache_dir.glob(f"{prefix}*.json") if p.stat().st_mtime >= limit)

    def read(self, label):
        return json.loads((self.cache_dir / f"{label}.json").read_text())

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
    min_price = f.get("min_price")
    price_range = (f"min:{min_price}," if min_price else "") + f"max:{f['max_price']}"
    price_label = f"{min_price}_{f['max_price']}" if min_price else f"{f['max_price']}"
    listings = {}
    for city in cfg["cities"]:
        for page in range(1, f["max_pages_per_city"] + 1):
            raw = caller.call(
                "sale", f"sale_{price_label}_y{year_label}_{slug(city)}_p{page}", search_listings, api_key, city,
                search_type="For_Sale", page=page, propertyType=f["property_types"],
                priceRange=price_range, yearBuiltRange=year_range, pending="false",
            )
            for r in raw.get("searchResults", []):
                listing = parse_sale_listing(r)
                listings[listing["property_id"]] = listing
            if not raw.get("nextPage"):
                break
    return list(listings.values())


def rent_year_filter(cfg):
    """(label part, yearBuiltRange) for rent searches. `rent.min_year_built` null drops the filter: most old-city rentals list no build year."""
    year = cfg["rent"].get("min_year_built", cfg["filters"]["min_year_built"])
    return (year or "any"), (f"min:{year}" if year else None)


def fetch_rent_comps(caller, api_key, cfg):
    """Rent comps for the cities with enough candidates; every other city falls back to the pooled comps."""
    rent = cfg["rent"]
    year_label, year_range = rent_year_filter(cfg)
    comps = {}
    for city in rent["fetch_cities"]:
        raw = caller.call(
            "rent", f"rent_y{year_label}_{slug(city)}", search_listings, api_key, city,
            search_type="For_Rent", propertyType=rent["property_types"],
            daysOnMarketMax=rent["max_days_on_market"], yearBuiltRange=year_range,
        )
        comps[city] = usable_comps([parse_rent_comp(r) for r in raw.get("searchResults", [])])
    seen = set()  # the same rental can come back from two cities' searches
    for city, found in comps.items():
        comps[city] = [c for c in found if c["property_id"] not in seen and not seen.add(c["property_id"])]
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


def tax_floor(rate, source, rules):
    """(rate, source, floored). `tax_actual_rules.min_rate_after_sale_pct` is the least a buyer should expect to pay: in Allegheny County the
    current bill reflects 2012 values, but a school-district appeal after a sale, or the court-ordered 2027 reassessment, moves it toward
    millage x common level ratio x price (about 2.66% x 49.3% = 1.3%)."""
    floor = rules.get("min_rate_after_sale_pct")
    if floor and rate < floor:
        return floor, f"expected after a sale; current bill {rate:.2f}%" + (f", {source}" if source else ""), True
    return rate, source, False


def cached_local_comps(caller, region, known):
    """(search centers, new comps) from every unexpired local rent search in the cache, keeping only rentals in `region` (a state code): the
    cache holds every market's searches, and Texas rentals once made up 23% of Pittsburgh's comps. Adds the new ids to `known`."""
    centers, comps = [], []
    for label in caller.fresh_labels("rentlocal_", "rent"):
        match = LOCAL_LABEL.match(label)
        found = [c for c in usable_comps([parse_rent_comp(r) for r in caller.read(label).get("searchResults", [])]) if c.get("state") == region] if match else []
        if not found:
            continue
        centers.append((float(match.group(1)), float(match.group(2))))
        for comp in found:
            if comp["property_id"] not in known:
                known.add(comp["property_id"])
                comps.append(comp)
    return centers, comps


def requested_breakdowns(asks, final, prelim, screened_out, model, cfg, get_facts, rescore, prelim_row):
    """Homes the operator asked to see in full (`detail_properties`: [{"property_id", optional "rent" and "rent_note"}]), scored like any
    other home whether or not they made the shortlist; screened-out listings too, since the operator chose them. A stated `rent` (e.g. the
    in-place leases) replaces the model's estimate, with the worst-case band scaled to match."""
    checked = {c["property_id"]: c for c in final}
    unchecked = {c["property_id"]: c for c in prelim}
    rejected = {c["property_id"]: c for c in screened_out if c.get("sqft") and c.get("beds") and c.get("year_built")}
    asks_by_address = {}
    out = []
    for ask in asks:
        pid = str(ask["property_id"])
        row = checked.get(pid)
        if row is None:
            base = unchecked.get(pid) or (prelim_row(rejected[pid], model, asks_by_address) if pid in rejected else None)
            row = rescore(base, get_facts(base)) if base else None
        if row is None:
            print(f"Requested breakdown {pid}: not among this run's listings (sold, off-market, or outside the searched area)")
            continue
        if ask.get("rent"):
            scale = ask["rent"] / row["estimated_monthly_rent"]
            rents = (ask["rent"], row["rent_low"] * scale, row["rent_high"] * scale)
            row = {**row, **score_with_stress(row, rents, cfg, row["tax_rate_pct"], row["hoa_monthly"])}
        out.append({**row, "requested": True, "rent_note": ask.get("rent_note"), "excluded_reason": row.get("excluded_reason")})
    return out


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

    # Where one city name covers the whole market (Pittsburgh), the search list is zips and the screen checks zips instead of city limits.
    allowed_zips = set(cfg["allowed_zips"]) if cfg.get("allowed_zips") else None
    allowed_cities = None if allowed_zips else {c.split(",")[0].strip().lower() for c in cfg["cities"]} | {c.lower() for c in cfg.get("also_allow_places", [])}
    max_units = f.get("max_units", 2)
    deduped = {(l["address"], l["zip"]): l for l in impute_duplex_sqft(listings, max_units)}  # one address can appear under several property_ids
    rules = cfg["tax_actual_rules"]
    # Real city limits and school district for every home, from Census boundaries (free): listing cities are mailing or agent-entered names.
    detail_cache = PROJECT_ROOT / "cache"
    points = [(l["lat"], l["lon"]) for l in deduped.values() if l.get("lat") is not None] + detail_points(detail_cache, rules)
    geo_table = lookup_places(points, detail_cache / "geo_lookup.json")
    for listing in deduped.values():
        apply_geo(listing, geo_table)
    district_rates = observed_district_rates(detail_cache, geo_table, rules)
    cheap_ids = implausibly_cheap(list(deduped.values()), f["min_price_per_sqft_ratio"])
    kept, screened_out = [], []
    for listing in deduped.values():
        reason = screen_listing(
            listing, max_price=f["max_price"], min_year_built=f["min_year_built"], max_year_built=f.get("max_year_built"),
            exclude_patterns=cfg["exclude_description_patterns"], min_beds=f["min_beds"], allowed_cities=allowed_cities, cheap_ids=cheap_ids,
            exclude_foreclosures=f.get("exclude_foreclosures", True), min_price=f.get("min_price"), allowed_zips=allowed_zips, max_units=max_units,
            allowed_types=tuple(f.get("allowed_types", ("single_family", "multi_family"))),
        )
        units = unit_count(listing)
        owner_utilities = (units or 2) * a.get("owner_utilities_per_unit_monthly", 0) if listing["property_type"] == "multi_family" else 0
        (screened_out if reason else kept).append({**listing, "excluded_reason": reason, "units": units, "owner_utilities_monthly": owner_utilities})

    # Preliminary pass: guessed per-city tax and default HOA. Each listing also gets a best-case score (lowest tax we would
    # believe, no HOA), which bounds how much real data could help it and decides who gets checked.
    rank_metric = cfg["ranking"]["metric"]

    def assumed_tax(listing):
        return assumed_tax_rate(listing, district_rates, a["property_tax_rate_pct_by_city"], a["property_tax_rate_pct"])

    def prelim_row(listing, model, asks):
        # Homes without a Realtor value estimate (most new builds) would otherwise get the median value and escape the correction
        # for cheap-per-sqft homes. The estimate runs at ~0.99x list price for 90% of homes, so the list price stands in.
        modeled, value_source = rent_model_input(listing)
        rents = model.predict_listing(modeled)
        if listing["property_type"] == "multi_family":
            # Splitting a building into equal units prices each like a listed apartment; measured against full rent rolls the result runs
            # high (Pittsburgh: median 1.43x over 11 buildings), so `rent.multi_unit_factor` scales it back. Dallas leaves it at 1.
            rents = tuple(r * cfg["rent"].get("multi_unit_factor", 1.0) for r in rents)
        # The same house is also listed for rent: its own asking rent is better evidence than the model. Weighted by inverse variance
        # of the asking-rent noise (~7% SD) against the model's held-out error (~8.7%), i.e. about 0.6 on the ask. Pittsburgh's error is
        # 12.6% (leave-one-out on 109 house comps, 2026-12-05), so `rent.own_ask_weight` is 0.75 there.
        own_ask = asks.get((listing["address"], listing["zip"]))
        if own_ask:
            factor = math.exp(cfg["rent"].get("own_ask_weight", OWN_ASK_WEIGHT) * (math.log(own_ask) - math.log(rents[0])))
            rents = tuple(r * factor for r in rents)
        adjustment, evidence = model.local_adjustment(listing.get("lat"), listing.get("lon"), listing.get("address"))
        assumed, tax_basis = assumed_tax(listing)
        best_tax = min(assumed, rules["min_credible_rate_pct"]) if listing["year_built"] <= rules["max_year_built"] else assumed
        assumed, best_tax = tax_floor(assumed, "", rules)[0], tax_floor(best_tax, "", rules)[0]
        best_case = score_with_stress(listing, rents, cfg, best_tax, 0)[rank_metric]
        scored = score_with_stress(listing, rents, cfg, assumed, a["hoa_default_monthly"])
        return {**listing, **scored, "rank_score": scored[rank_metric],
                "local_rent_adjust_pct": round((math.exp(adjustment) - 1) * 100, 1), "local_rent_evidence": round(evidence, 1),
                "rent_value_effect_pct": round(model.value_effect_pct(modeled), 1), "value_source": value_source, "own_rent_ask": own_ask,
                "rent_method": f"regression(n={model.n})", "best_case_score": best_case}

    def build_prelim(comps):
        model = RentModel(comps, spatial=cfg["rent"].get("spatial"), **cfg["rent"].get("model", {}))
        asks = {(c["address"], c["zip"]): c["price"] for c in comps if c.get("address")}
        rows = [prelim_row(listing, model, asks) for listing in kept]
        rows.sort(key=lambda c: c["rank_score"], reverse=True)
        return rows

    prelim = build_prelim(pooled_comps)

    # Local rent comps: the city-wide comps are thin around many leaders, so add rentals found by coordinate searches around them.
    # Every unexpired local search already in the cache is reused (a rental near a leader is useful whichever week it was found); a
    # search is bought only for leaders that no cached search covers, one per cluster of nearby uncovered leaders (1 credit each).
    local = cfg["rent"].get("local")
    local_found = reused = 0
    if local:
        rent_cfg = cfg["rent"]
        known = {c["property_id"] for c in pooled_comps}
        centers, extra = cached_local_comps(caller, cfg.get("region", "TX"), known)
        pooled_comps += extra
        reused = len(extra)
        prelim = build_prelim(pooled_comps)
        targets = [lead for lead, _ in group_neighborhoods(prelim, cfg["neighborhood"]["radius_miles"]) if lead.get("lat") and lead.get("lon")][: local["targets"]]
        uncovered = [t for t in targets if not any(miles_between(t["lat"], t["lon"], la, lo) <= local["cover_miles"] for la, lo in centers)]
        for center, members in greedy_clusters(uncovered, local["cluster_radius_miles"])[: local["max_calls"]]:
            raw = caller.call(
                "rent", f"rentlocal_{center['lat']:.4f}_{center['lon']:.4f}_{local['search_radius_miles']:g}", search_by_coordinates, api_key,
                center["lat"], center["lon"], local["search_radius_miles"], search_type="For_Rent", propertyType=rent_cfg["property_types"],
                daysOnMarketMax=rent_cfg["max_days_on_market"], yearBuiltRange=rent_year_filter(cfg)[1])
            for comp in usable_comps([parse_rent_comp(r) for r in raw.get("searchResults", [])]):
                if comp["property_id"] not in known:
                    known.add(comp["property_id"])
                    pooled_comps.append(comp)
                    local_found += 1
        prelim = build_prelim(pooled_comps)
        print(f"Local rent comps: {reused} reused from cached searches, {local_found} newly fetched for {len(uncovered)} of the top {len(targets)} "
              f"candidates not covered; rent model uses {len(pooled_comps)} comps")

    def get_facts(p):
        raw = caller.call("details", f"details_{p['property_id']}", get_details, api_key, p["property_id"])
        return {**extract_detail_facts(raw), "location": extract_location_facts(raw, isd=p.get("isd"))}

    def rescore(p, facts):
        assumed, tax_basis = assumed_tax(p)
        if p["property_type"] == "multi_family" and facts.get("units") and 1 < facts["units"] <= max_units:
            p = {**p, "units": facts["units"], "owner_utilities_monthly": facts["units"] * a.get("owner_utilities_per_unit_monthly", 0)}
        # Leases in place are evidence of what this building actually rents for, weighted like a home's own rental ask.
        in_place, weight = facts.get("in_place_rent"), cfg["rent"].get("in_place_weight", 0)
        if in_place and weight:
            factor = math.exp(weight * (math.log(in_place) - math.log(p["estimated_monthly_rent"])))
            p = {**p, "estimated_monthly_rent": p["estimated_monthly_rent"] * factor, "rent_low": p["rent_low"] * factor,
                 "rent_high": p["rent_high"] * factor, "in_place_rent": in_place,
                 "rent_note": f"model estimate blended with in-place leases (${in_place:,.0f}/month)"}
        actual_rate = tax_rate_from_facts(facts, p["price"], rules)
        use_actual = bool(actual_rate) and actual_rate >= rules["min_credible_rate_pct"] and p["year_built"] <= rules["max_year_built"]
        hoa_known = facts["hoa_monthly"] is not None
        tax_rate, tax_source, floored = tax_floor(actual_rate if use_actual else assumed, "actual" if use_actual else tax_basis, rules)
        scored = score_with_stress(p, (p["estimated_monthly_rent"], p["rent_low"], p["rent_high"]), cfg, tax_rate,
                                   facts["hoa_monthly"] if hoa_known else a["hoa_default_monthly"])
        gap = None if p["is_new_construction"] or not p["realtor_estimate"] else round((p["realtor_estimate"] / p["price"] - 1) * 100, 1)
        loc = facts["location"]
        return {**p, **scored, "rank_score": scored[rank_metric], "schools": loc["schools"], "flood_zone": loc["flood_zone"],
                "flood_factor": loc["flood_factor"], "tax_source": tax_source, "tax_floored": floored,
                "hoa_source": "actual" if hoa_known else "assumed", "estimate_gap_pct": gap,
                "days_listed": days_listed(p["list_date"]), "days_since_first_listed": days_listed(facts.get("first_listed")),
                "peak_price": facts.get("peak_price"), "assessed_value": facts.get("assessed_value")}

    # One opportunity per neighborhood: the best home (by estimate) represents it, and its neighbours are listed on its card. The bound that
    # decides who is worth a detail call uses the best case of any home in the neighborhood.
    groups = group_neighborhoods(prelim, cfg["neighborhood"]["radius_miles"])
    for number, (lead, members) in enumerate(groups, 1):
        for member in members:
            member["neighborhood"] = number
    reps = [{**lead, "best_case_score": max(m["best_case_score"] for m in members), "neighbors": [neighbor_summary(m) for m in members[1:]]}
            for lead, members in groups]
    dc = cfg["detail_check"]
    final, stop_reason = check_with_real_data(reps, shortlist_size=cfg["shortlist_size"], min_checked=dc["min"], max_checked=dc["max"],
                                              get_facts=get_facts, rescore=rescore, max_per_city=cfg["ranking"].get("max_per_city"),
                                              cap_by=cfg["ranking"].get("cap_by", "city"))
    final.sort(key=lambda c: c["rank_score"], reverse=True)
    shortlist = top_with_city_cap(final, cfg["shortlist_size"], cfg["ranking"].get("max_per_city"), cfg["ranking"].get("cap_by", "city"))
    poi_path = PROJECT_ROOT / cfg.get("poi_file", "cache/osm_poi.json")
    poi = json.loads(poi_path.read_text()) if poi_path.exists() else None
    if poi is None:
        print(f"No {poi_path.name}: cards will have no distances (run tools/fetch_poi.py --config ...)")
    rent_model = RentModel(pooled_comps, spatial=cfg["rent"].get("spatial"), **cfg["rent"].get("model", {}))
    for c in shortlist:
        if poi and c.get("lat") and c.get("lon"):
            c["distances"] = location_features(c["lat"], c["lon"], poi)
        c["zip_rent_premium_pct"] = rent_model.zip_premium_pct(c["zip"])

    requested = requested_breakdowns(cfg.get("detail_properties") or [], final, prelim, screened_out, rent_model, cfg, get_facts, rescore, prelim_row)

    # Display only, after tax and the cap have used the real city: inside Pittsburgh every card would otherwise just say "Pittsburgh".
    zip_labels = cfg.get("zip_labels") or {}
    for c in final + requested:
        if c.get("zip") in zip_labels:
            c["city"] = f"{zip_labels[c['zip']]} {c['zip']}"

    cols = ["property_id", "address", "city", "zip", "county", "price", "sqft", "beds", "baths", "year_built", "estimated_monthly_rent", "rent_low", "rent_high", "breakeven_price", "discount_needed_pct",
            "breakeven_rent", "rent_cushion_pct", "cash_on_cash_pct", "monthly_cash_flow", "stress_cash_flow", "cap_rate_pct", "hoa_monthly", "hoa_source",
            "tax_rate_pct", "tax_source", "rent_method", "neighborhood", "isd", "price_reduced_amount", "list_date", "is_new_construction", "mud_pid_mentioned",
            "tenant_occupied", "has_specials", "incentives_mentioned", "reo_or_as_is", "address_city", "estimate_gap_pct", "url"]
    write_csv(run_dir / "candidates_scored.csv", final, cols)
    write_csv(run_dir / "screened_out.csv", screened_out, ["address", "city", "price", "property_type", "year_built", "excluded_reason", "url"])
    (run_dir / "shortlist.json").write_text(json.dumps(shortlist, indent=2))
    write_csv(run_dir / "listings_snapshot.csv", prelim, ["property_id", "address", "city", "isd", "neighborhood", "zip", "price", "price_reduced_amount", "list_date", "tax_rate_pct", "hoa_monthly",
                                                          "sqft", "beds", "year_built", "estimated_monthly_rent", "rent_cushion_pct", "cash_on_cash_pct", "breakeven_price", "url"])
    stop_text = STOP_TEXT[stop_reason]
    if stop_reason == "cap":
        cutoff = shortlist[-1]["rank_score"]
        checked_now = {c["property_id"] for c in final}
        open_cases = sum(1 for p in reps if p["property_id"] not in checked_now and p["best_case_score"] >= cutoff)
        stop_text = (STOP_TEXT["bound"] if open_cases == 0 else
                     stop_text + f"; {open_cases} unchecked listings could still reach the top {cfg['shortlist_size']}, so finishing the check would cost up to {open_cases} more credits")
    funnel = (f"{len(deduped)} unique listings, {len(kept)} passed screening, {len(groups)} distinct neighborhoods (homes within {cfg['neighborhood']['radius_miles']:g} mi in one school district count once), "
              f"{len(final)} neighborhoods checked against real tax/HOA ({stop_text})")
    (run_dir / "run_config.json").write_text(json.dumps({"run_at": datetime.datetime.now().isoformat(timespec="seconds"), "funnel": funnel, **cfg}, indent=2))
    (run_dir / "requested.json").write_text(json.dumps(requested, indent=2))
    (run_dir / "explorer.html").write_text(render_explorer(shortlist, requested, cfg))
    write_report(run_dir / "report.md", shortlist, funnel, cfg)
    (run_dir / "review_facts.md").write_text(build_review_facts(shortlist, cfg))

    credits = (f"{caller.last_credit_info['remaining']}/{caller.last_credit_info['limit']} credits remaining (vendor-reported)"
               if caller.last_credit_info else "all responses came from the cache")
    print(f"\nAPI credits: {caller.live_calls} live calls this run; {credits}")
    print(f"\n{funnel}")
    print("Screened out by reason:", dict(Counter(s["excluded_reason"] for s in screened_out).most_common()))
    print(f"\n{'ADDRESS':<24} {'CITY':<9} {'PRICE':>8} {'SQFT':>5} {'RENT':>6} {'B/E':>6} {'COC%':>6} {'CF':>6} {'WORST':>7} {'HOA':>4}  FLAGS")
    for c in shortlist:
        print(f"{c['address'][:24]:<24} {c['city'][:9]:<9} {c['price']:>8,.0f} {c['sqft']:>5,.0f} {c['estimated_monthly_rent']:>6,.0f} "
              f"{c['breakeven_rent']:>6,.0f} {c['cash_on_cash_pct']:>+5.1f}% {c['monthly_cash_flow']:>6,.0f} {c['stress_cash_flow']:>7,.0f} {c['hoa_monthly']:>4.0f}  {flag_text(c)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
