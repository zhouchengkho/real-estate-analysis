import datetime
import re

from src.candidates import description_bedroom_count
from src.financials import maintenance_rate_pct
from src.report import rent_error_text

COMPLETION_RE = re.compile(r"move[- ]in|quick move|available now|completed|ready now|ready for|turnkey|built in (19|20)\d\d", re.I)


def home_notes(c, cfg):
    """Objective, rule-based cautions for one shortlisted home. Judgment beyond these rules is the agent's job."""
    a = cfg["assumptions"]
    age = max(a.get("as_of_year", datetime.date.today().year) - c["year_built"], 0)
    notes = []
    # Only this year's builds can still be unfinished; anything built in an earlier year is a completed home.
    if c["is_new_construction"] and c["year_built"] >= a.get("as_of_year", datetime.date.today().year) and not COMPLETION_RE.search(c["description"] or ""):
        notes.append("description never says the home is finished (completion unverified)")
    if c["hoa_source"] == "assumed" and c["hoa_monthly"]:
        notes.append(f"HOA is assumed at ${c['hoa_monthly']:.0f}, not known")
    if c["tax_source"] != "actual":
        notes.append(f"tax is a {c['tax_rate_pct']:.2f}% assumption ({c['tax_source']}), since this home has no usable tax history")
    if c.get("incentives_mentioned") or c.get("has_specials"):
        notes.append("lender-tied incentive in the listing, so the price may include its cost")
    if c["price"] >= 0.97 * cfg["filters"]["max_price"]:
        notes.append("priced at the budget ceiling")
    if c.get("neighbors"):
        notes.append(f"{len(c['neighbors'])} other homes for sale in the same neighborhood, so several builder or resale options and some negotiating leverage")
    texas = cfg.get("region", "TX") == "TX"
    if c.get("owner_utilities_monthly"):
        notes.append(f"owner pays water/sewer, assumed ${c['owner_utilities_monthly']:.0f}/month for {c.get('units') or 2} units; get the actual bills")
    if c.get("incorporated") is False and texas:
        notes.append("outside city limits (no city tax, but check for a MUD or PID, common outside city limits)")
    if c.get("mud_pid_mentioned") and texas:
        notes.append("mentions a MUD/PID district, whose tax is not in the numbers")
    if c.get("tenant_occupied"):
        notes.append("mentions a tenant or lease")
    first = c.get("days_since_first_listed")
    if first and first > 1.5 * (c.get("days_listed") or 0) and first - (c.get("days_listed") or 0) > 30:
        peak = c.get("peak_price")
        fall = f", from as high as ${peak:,.0f}" if peak and peak > c["price"] else ""
        notes.append(f"first listed {first} days ago (the {c['days_listed']}-day count restarted on a relisting){fall}")
    if c.get("assessed_value") and c["assessed_value"] > 1.1 * c["price"]:
        notes.append(f"county assessment ${c['assessed_value']:,.0f} is {(c['assessed_value'] / c['price'] - 1) * 100:.0f}% above the price; "
                     "if the bill is not reset to the sale price, tax runs higher than modelled")
    if c.get("own_rent_ask"):
        notes.append(f"this house is also listed for rent at ${c['own_rent_ask']:,.0f}; the rent estimate blends that ask with the model")
    if c.get("reo_or_as_is"):
        notes.append("reads like a bank-owned, VA/HUD or as-is sale: expect condition problems and no seller repairs, and the list price may have been cut repeatedly")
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


def money(x):
    return f"{'-' if x < 0 else '+'}${abs(x):,.0f}"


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
        f"{'negative' if max(worst) < 0 else ('positive' if min(worst) >= 0 else 'not all negative')}, ranging from {money(min(worst))} to {money(max(worst))} a month. "
        f"Treat this list as where to negotiate, not where to buy. Rent has {rent_error_text(cfg)}, so ranks beyond the first few are close to a tie.",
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
    unseen = ("MUD/PID district taxes; whether 'actual' tax rates include a homestead exemption an investor will not get; "
              if cfg.get("region", "TX") == "TX" else
              "whether the school district appeals the assessment after the sale (the 'actual' tax is the seller's current bill; an appeal resets "
              "it to about price x the county's common level ratio); whether the seller's bill carries a homestead or senior exemption; ")
    lines += ["", f"Not visible in the data: {unseen}asking versus achieved rent; and the repair reserve is an age bracket, not an inspection."]
    return "\n".join(lines) + "\n"
