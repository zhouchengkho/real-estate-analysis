import datetime
import re

from src.candidates import description_bedroom_count
from src.financials import maintenance_rate_pct

COMPLETION_RE = re.compile(r"move[- ]in|quick move|available now|completed|ready now|ready for|turnkey|built in (19|20)\d\d", re.I)


def home_notes(c, cfg):
    """Objective, rule-based cautions for one shortlisted home. Judgment beyond these rules is the agent's job."""
    a = cfg["assumptions"]
    age = max(a.get("as_of_year", datetime.date.today().year) - c["year_built"], 0)
    notes = []
    # Only this year's builds can still be unfinished; anything built in an earlier year is a completed home.
    if c["is_new_construction"] and c["year_built"] >= a.get("as_of_year", datetime.date.today().year) and not COMPLETION_RE.search(c["description"] or ""):
        notes.append("description never says the home is finished (completion unverified)")
    if c["hoa_source"] == "assumed":
        notes.append(f"HOA is assumed at ${c['hoa_monthly']:.0f}, not known")
    if c["tax_source"] != "actual":
        notes.append(f"tax is a {c['tax_rate_pct']:.2f}% city assumption (new build, no usable tax history)")
    if c.get("incentives_mentioned") or c.get("has_specials"):
        notes.append("lender-tied incentive in the listing, so the price may include its cost")
    if c["price"] >= 0.97 * cfg["filters"]["max_price"]:
        notes.append("priced at the budget ceiling")
    if c.get("same_plan_count", 1) > 1:
        notes.append(f"{c['same_plan_count']} listings of the same builder plan, so not independent opportunities")
    if c.get("mud_pid_mentioned"):
        notes.append("mentions a MUD/PID district, whose tax is not in the numbers")
    if c.get("tenant_occupied"):
        notes.append("mentions a tenant or lease")
    if c.get("estimate_gap_pct") is not None and abs(c["estimate_gap_pct"]) > 20:
        notes.append(f"Realtor value estimate is {c['estimate_gap_pct']:+.0f}% from list, usually a bad estimate")
    stated_beds = description_bedroom_count(c["description"])
    if stated_beds and c["beds"] and stated_beds < c["beds"]:
        notes.append(f"description counts {stated_beds} bedrooms but the listing says {c['beds']:.0f}, (the extra room may be an office); the rent model is driven by size, not bedroom count, so the estimate barely moves")
    estimate = c.get("realtor_estimate")
    if estimate and c["price"] > 1.15 * estimate:
        notes.append(f"priced {(c['price'] / estimate - 1) * 100:.0f}% above Realtor's own value estimate (weak on new builds, but not ignorable)")
    shift = c.get("local_rent_adjust_pct")
    if shift is not None and abs(shift) >= 5:
        thin = c.get("local_rent_evidence", 0) < 1.5
        notes.append(f"rent was moved {shift:+.0f}% by nearby rentals' rents" + (" (thin evidence: about one nearby rental)" if thin else ""))
    effect = c.get("rent_value_effect_pct")
    if effect is not None and abs(effect) >= 5:
        source = "list price (no Realtor value estimate)" if c.get("value_source") == "list price" else "Realtor's value estimate"
        notes.append(f"rent was moved {effect:+.0f}% by this home's value ({source}): homes valued below comparable rentals rent for less")
    if c.get("motivated_seller"):
        notes.append("listing language signals a motivated seller (negotiating leverage)")
    reserve = maintenance_rate_pct(a, c["year_built"])
    if reserve > a["maintenance_rate_pct"]:
        notes.append(f"{age} years old, so the repair reserve is raised to {reserve:g}% of rent")
    return notes


def build_review_facts(shortlist, cfg):
    positives = [c for c in shortlist if c["monthly_cash_flow"] > 0]
    worst = [c["stress_cash_flow"] for c in shortlist]
    if positives:
        names = ", ".join(f"{c['address']} (+${c['monthly_cash_flow']:,.0f}/month)" for c in positives)
        head = f"{len(positives)} of {len(shortlist)} homes cash-flow in the base case: {names}."
    else:
        head = f"None of the {len(shortlist)} homes cash-flow in the base case."
    lines = [
        f"Bottom line: {head} In the worst case all {len(shortlist)} are "
        f"{'negative' if max(worst) < 0 else 'not all negative'}, from -${abs(min(worst)):,.0f} to -${abs(max(worst)):,.0f} a month. "
        "Treat this list as where to negotiate, not where to buy. Rent is typically off by about 9% (half of homes land within about 7%), so ranks beyond the first few are close to a tie.",
        "",
        "Facts per home (generated from the data):",
    ]
    for i, c in enumerate(shortlist, 1):
        cut = f", price cut ${c['price_reduced_amount']:,.0f}" if c.get("price_reduced_amount") else ""
        lines.append(
            f"{i}. {c['address']}, {c['city']}: built {c['year_built']}, listed {c['days_listed']} days{cut}. "
            f"HOA ${c['hoa_monthly']:.0f} ({c['hoa_source']}), tax {c['tax_rate_pct']:.2f}% ({c['tax_source']}). "
            f"Cash flow is zero at ${c['breakeven_price']:,.0f} versus ${c['price']:,.0f} list.")
        for note in home_notes(c, cfg):
            lines.append(f"   - {note}")
    lines += [
        "",
        "Not visible in the data: MUD/PID district taxes; whether 'actual' tax rates include a homestead exemption an investor will not get; "
        "asking versus achieved rent; and the repair reserve is an age bracket, not an inspection.",
    ]
    return "\n".join(lines) + "\n"
