import datetime


def monthly_mortgage_payment(loan_amount, annual_rate_pct, term_years):
    """Standard amortizing mortgage payment formula."""
    monthly_rate = annual_rate_pct / 100 / 12
    num_payments = term_years * 12
    if monthly_rate == 0:
        return loan_amount / num_payments
    return loan_amount * monthly_rate * (1 + monthly_rate) ** num_payments / ((1 + monthly_rate) ** num_payments - 1)


def maintenance_rate_pct(assumptions, year_built):
    """Repair reserve as a percent of rent. `maintenance_by_age` is [{"max_age": years or null, "rate_pct": n}, ...] in ascending
    age order; without it (or without a build year) the flat `maintenance_rate_pct` applies."""
    brackets = assumptions.get("maintenance_by_age")
    if not brackets or not year_built:
        return assumptions["maintenance_rate_pct"]
    age = max(assumptions.get("as_of_year", datetime.date.today().year) - year_built, 0)
    for bracket in brackets:
        if bracket["max_age"] is None or age <= bracket["max_age"]:
            return bracket["rate_pct"]
    return brackets[-1]["rate_pct"]


def describe_maintenance(assumptions):
    brackets = assumptions.get("maintenance_by_age")
    if not brackets:
        return f"{assumptions['maintenance_rate_pct']:g}% of rent"
    parts, previous = [], -1
    for b in brackets:
        label = f"{previous + 1}+ yrs" if b["max_age"] is None else (f"up to {b['max_age']} yrs" if previous < 0 else f"{previous + 1}-{b['max_age']} yrs")
        parts.append(f"{b['rate_pct']:g}% ({label})")
        previous = b["max_age"] if b["max_age"] is not None else previous
    return "an age-based " + ", ".join(parts) + " of rent"


def management_terms(assumptions):
    """(flat dollars per month, percent of rent) from assumptions["management_fee"] = {"type": "flat" | "percent", "value": n}."""
    fee = assumptions["management_fee"]
    if fee["type"] == "flat":
        return fee["value"], 0.0
    if fee["type"] == "percent":
        return 0.0, fee["value"]
    raise ValueError(f"management_fee.type must be 'flat' or 'percent', got {fee['type']!r}")


def insurance_terms(assumptions):
    """(flat dollars per month, percent of price per year). `home_insurance` = {"type": "percent" | "flat", "value": n}; the older
    `home_insurance_rate_pct` key still works as a percent of price."""
    setting = assumptions.get("home_insurance") or {"type": "percent", "value": assumptions["home_insurance_rate_pct"]}
    if setting["type"] == "percent":
        return 0.0, setting["value"]
    if setting["type"] == "flat":
        return setting["value"], 0.0
    raise ValueError(f"home_insurance.type must be 'percent' or 'flat', got {setting['type']!r}")


def describe_insurance(assumptions):
    flat, pct = insurance_terms(assumptions)
    return f"${flat:,.0f}/month" if flat else f"{pct:g}% of price"


def describe_management(assumptions):
    flat, pct = management_terms(assumptions)
    return f"${flat:,.0f}/month" if flat else f"{pct:g}% of rent"


def score_candidate(candidate, *, monthly_rent, assumptions):
    """Attach cash-flow/cap-rate/cash-on-cash metrics to a parsed candidate dict.

    `assumptions` keys: down_payment_pct, loan_term_years, closing_cost_pct,
    vacancy_rate_pct, maintenance_rate_pct (and optional maintenance_by_age), management_fee,
    property_tax_rate_pct, home_insurance (or the older home_insurance_rate_pct), interest_rate_pct.
    All rates are annual percentages (e.g. 20.0 means 20%) unless noted otherwise.
    """
    price = candidate["price"]
    # Owner-paid utilities (water/sewer on a multi-unit building) behave like HOA dues: a fixed monthly cost that does not scale with price.
    hoa_monthly = (candidate.get("hoa_monthly") or 0) + (candidate.get("owner_utilities_monthly") or 0)

    down_payment = price * assumptions["down_payment_pct"] / 100
    loan_amount = price - down_payment
    mortgage_payment = monthly_mortgage_payment(
        loan_amount, assumptions["interest_rate_pct"], assumptions["loan_term_years"]
    )

    monthly_tax = price * assumptions["property_tax_rate_pct"] / 100 / 12
    insurance_flat, insurance_pct = insurance_terms(assumptions)
    monthly_insurance = price * insurance_pct / 100 / 12 + insurance_flat
    vacancy_reserve = monthly_rent * assumptions["vacancy_rate_pct"] / 100
    maintenance_pct = maintenance_rate_pct(assumptions, candidate.get("year_built"))
    maintenance_reserve = monthly_rent * maintenance_pct / 100
    management_flat, management_pct = management_terms(assumptions)
    management_fee = monthly_rent * management_pct / 100 + management_flat

    operating_expenses = (
        monthly_tax + monthly_insurance + hoa_monthly + vacancy_reserve + maintenance_reserve + management_fee
    )
    monthly_cash_flow = monthly_rent - operating_expenses - mortgage_payment

    # Rent at which cash flow is exactly zero: fixed costs divided by the share of rent left after rent-based reserves.
    rent_share = 1 - (assumptions["vacancy_rate_pct"] + maintenance_pct + management_pct) / 100
    breakeven_rent = (monthly_tax + monthly_insurance + hoa_monthly + management_flat + mortgage_payment) / rent_share

    # Cash flow is linear in price, so the price at which it hits zero has a closed form.
    cost_per_price_dollar = (
        (1 - assumptions["down_payment_pct"] / 100) * monthly_mortgage_payment(1.0, assumptions["interest_rate_pct"], assumptions["loan_term_years"])
        + (assumptions["property_tax_rate_pct"] + insurance_pct) / 100 / 12
    )
    breakeven_price = (monthly_rent * rent_share - hoa_monthly - management_flat - insurance_flat) / cost_per_price_dollar

    annual_noi = (monthly_rent - operating_expenses) * 12
    cap_rate_pct = annual_noi / price * 100 if price else None

    closing_costs = price * assumptions["closing_cost_pct"] / 100
    total_cash_invested = down_payment + closing_costs
    cash_on_cash_pct = (monthly_cash_flow * 12) / total_cash_invested * 100 if total_cash_invested else None

    return {
        **candidate,
        "estimated_monthly_rent": round(monthly_rent, 2),
        "mortgage_payment": round(mortgage_payment, 2),
        "monthly_tax": round(monthly_tax, 2),
        "monthly_insurance": round(monthly_insurance, 2),
        "monthly_cash_flow": round(monthly_cash_flow, 2),
        "breakeven_rent": round(breakeven_rent, 2),
        "rent_cushion_pct": round((monthly_rent / breakeven_rent - 1) * 100, 1),
        "breakeven_price": round(breakeven_price),
        "discount_needed_pct": round((1 - breakeven_price / price) * 100, 1),
        "cap_rate_pct": round(cap_rate_pct, 2) if cap_rate_pct is not None else None,
        "cash_on_cash_pct": round(cash_on_cash_pct, 2) if cash_on_cash_pct is not None else None,
    }
