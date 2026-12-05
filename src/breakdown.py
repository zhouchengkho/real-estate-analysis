"""Line-by-line monthly cash flow for one scored home: the static table in the email, and the starting inputs for the interactive explorer.

Both use the formulas of `financials.score_candidate`; the explorer's JavaScript repeats them, and tests hold the two Python paths together."""
import html

from src.candidates import type_label
from src.financials import insurance_terms, maintenance_rate_pct, management_terms, monthly_mortgage_payment


def explorer_inputs(c, cfg):
    """The adjustable numbers behind one home's cash flow, as plain monthly/annual amounts and percents."""
    a = cfg["assumptions"]
    ins_flat, ins_pct = insurance_terms(a)
    mgmt_flat, mgmt_pct = management_terms(a)
    return {
        "price": c["price"], "rent": c["estimated_monthly_rent"], "rent_low": c.get("rent_low"), "rent_high": c.get("rent_high"),
        "tax_annual": round(c["price"] * c["tax_rate_pct"] / 100), "tax_follows_price": bool(c.get("tax_floored")) or not cfg.get("tax_actual_rules", {}).get("bill_carries_over", False),
        "insurance_pct": ins_pct, "insurance_flat": ins_flat, "hoa": c.get("hoa_monthly") or 0, "utilities": c.get("owner_utilities_monthly") or 0,
        "vacancy_pct": a["vacancy_rate_pct"], "maintenance_pct": maintenance_rate_pct(a, c.get("year_built")),
        "management_pct": mgmt_pct, "management_flat": mgmt_flat, "down_pct": a["down_payment_pct"], "rate_pct": a["interest_rate_pct"],
        "term_years": a["loan_term_years"], "closing_pct": a["closing_cost_pct"],
    }


def cash_flow_lines(inputs):
    """Monthly lines for `explorer_inputs`: (rent, [(label, amount)], noi, mortgage, cash_flow, summary dict)."""
    i = inputs
    loan = i["price"] * (1 - i["down_pct"] / 100)
    mortgage = monthly_mortgage_payment(loan, i["rate_pct"], i["term_years"])
    rent = i["rent"]
    expenses = [
        ("Vacancy", rent * i["vacancy_pct"] / 100),
        ("Repairs and capex reserve", rent * i["maintenance_pct"] / 100),
        ("Management", rent * i["management_pct"] / 100 + i["management_flat"]),
        ("Property tax", i["tax_annual"] / 12),
        ("Insurance", i["price"] * i["insurance_pct"] / 100 / 12 + i["insurance_flat"]),
        ("HOA", i["hoa"]),
        ("Owner-paid utilities", i["utilities"]),
    ]
    noi = rent - sum(v for _, v in expenses)
    cash_flow = noi - mortgage
    invested = i["price"] * (i["down_pct"] + i["closing_pct"]) / 100
    principal = mortgage - loan * i["rate_pct"] / 100 / 12
    # Price at which cash flow is zero: everything that scales with price moves together (tax only where the county reassesses at sale).
    share = 1 - (i["vacancy_pct"] + i["maintenance_pct"] + i["management_pct"]) / 100
    tax_rate = i["tax_annual"] / i["price"] if i["tax_follows_price"] else 0
    per_dollar = (1 - i["down_pct"] / 100) * monthly_mortgage_payment(1.0, i["rate_pct"], i["term_years"]) + (tax_rate + i["insurance_pct"] / 100) / 12
    fixed = i["hoa"] + i["utilities"] + i["management_flat"] + i["insurance_flat"] + (0 if i["tax_follows_price"] else i["tax_annual"] / 12)
    return rent, expenses, noi, mortgage, cash_flow, {"breakeven_price": (rent * share - fixed) / per_dollar,
        "cap_rate_pct": noi * 12 / i["price"] * 100, "cash_on_cash_pct": cash_flow * 12 / invested * 100 if invested else None,
        "cash_invested": invested, "loan": loan, "principal_month1": principal,
    }


def render_breakdown_html(c, cfg):
    """Email-safe (inline styles, no script) cash-flow table for one home."""
    e = html.escape
    inputs = explorer_inputs(c, cfg)
    rent, expenses, noi, mortgage, cash_flow, s = cash_flow_lines(inputs)
    td = "padding:6px 12px;border-bottom:1px solid #e5e5e5;"
    num = td + "text-align:right;white-space:nowrap;"

    def row(label, amount, note="", bold=False):
        w = "font-weight:700;" if bold else ""
        return f'<tr><td style="{td}{w}">{e(label)}</td><td style="{num}{w}">{"-" if amount < 0 else ""}${abs(amount):,.0f}</td><td style="{td}color:#666;">{e(note)}</td></tr>'

    notes = {
        "Vacancy": f'{inputs["vacancy_pct"]:g}% of rent', "Repairs and capex reserve": f'{inputs["maintenance_pct"]:g}% of rent (age bracket)',
        "Management": f'{inputs["management_pct"]:g}% of rent' + (f' + ${inputs["management_flat"]:.0f}' if inputs["management_flat"] else ""),
        "Property tax": f'${inputs["tax_annual"]:,.0f}/yr ({c.get("tax_source", "")})', "Insurance": f'{inputs["insurance_pct"]:g}% of price/yr' if inputs["insurance_pct"] else "",
        "HOA": c.get("hoa_source", ""), "Owner-paid utilities": "water/sewer" if inputs["utilities"] else "",
    }
    rent_note = c.get("rent_note") or (f'model estimate, range ${c["rent_low"]:,}-${c["rent_high"]:,}' if c.get("rent_low") else "")
    rows = [row("Rent", rent, rent_note, True)]
    rows += [row(f"- {label}", -v, notes[label]) for label, v in expenses if v]
    rows += [row("Net operating income", noi, f'cap rate {s["cap_rate_pct"]:.1f}%', True),
             row("- Mortgage (principal + interest)", -mortgage, f'${s["loan"]:,.0f} at {inputs["rate_pct"]:g}%, {inputs["term_years"]} yr; ${s["principal_month1"]:,.0f} of it is principal in month 1'),
             row("Cash flow", cash_flow, f'cash-on-cash {s["cash_on_cash_pct"]:+.1f}% on ${s["cash_invested"]:,.0f} invested ({inputs["down_pct"]:g}% down + {inputs["closing_pct"]:g}% closing)', True)]
    return (f'<div style="margin:0 0 20px 0;max-width:700px;"><div style="font-size:19px;font-weight:700;margin-bottom:4px;">{e(c["address"])}, {e(c["city"])} '
            f'&middot; {e(type_label(c))} &middot; ${c["price"]:,.0f}</div><table style="border-collapse:collapse;font-size:16px;width:100%;">{"".join(rows)}</table>'
            f'<div style="font-size:14px;color:#666;margin-top:4px;">Cash flow is zero at ${s["breakeven_price"]:,.0f}. Worst case (low rent, higher vacancy): '
            f'{"-" if c["stress_cash_flow"] < 0 else ""}${abs(c["stress_cash_flow"]):,.0f}/month.</div></div>')
