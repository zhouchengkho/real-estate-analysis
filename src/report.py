import datetime
import html


def days_listed(list_date):
    return (datetime.date.today() - datetime.date.fromisoformat(list_date[:10])).days if list_date else None


def flag_text(c):
    flags = []
    if c.get("is_new_construction"):
        flags.append("new build")
    if c.get("clone_count", 1) > 1:
        flags.append(f"{c['clone_count']} identical")
    if c.get("hoa_source") == "assumed":
        flags.append("HOA assumed")
    if c.get("mud_pid_mentioned"):
        flags.append("MUD/PID?")
    if c.get("tenant_occupied"):
        flags.append("tenant?")
    if c.get("same_plan_count", 1) > 1:
        flags.append(f"{c['same_plan_count']} same plan")
    if c.get("has_specials") or c.get("incentives_mentioned"):
        flags.append("incentives")
    return ", ".join(flags)


def cut_text(c):
    cut = c.get("price_reduced_amount")
    return f", cut ${cut:,.0f}" if cut else ""


def money(x):
    return f"{'-' if x < 0 else ''}${abs(x):,.0f}"


def write_report(path, shortlist, funnel, cfg):
    a, s = cfg["assumptions"], cfg["stress"]
    lines = [
        f"# Deal screen, {datetime.date.today().isoformat()}", "",
        f"Corridor: {', '.join(c.split(',')[0] for c in cfg['cities'])}. Houses at or under ${cfg['filters']['max_price']:,}, built {cfg['filters']['min_year_built']} or later.", "",
        f"Funnel: {funnel}", "",
        f"Base case: {a['down_payment_pct']:.0f}% down, {a['interest_rate_pct']}% / {a['loan_term_years']}yr, {a['closing_cost_pct']}% closing, vacancy {a['vacancy_rate_pct']}%, "
        f"maintenance {a['maintenance_rate_pct']}%, self-managed, insurance {a['home_insurance_rate_pct']}% of price. "
        f"Stress case: the rent model's 25th-percentile rent, management {s['management_rate_pct']}%, vacancy {s['vacancy_rate_pct']}%.", "",
        "Ranked by rent cushion (estimated rent vs the rent needed to break even), which does not favour expensive houses the way raw dollars of cash flow do. "
        "Rent comes from a regression on asking-rent comps (about 10% typical error), so ranks close together are not meaningfully different. "
        "'Price where cash flow = 0' is the most you could pay and still break even in the base case; a negative percentage is the discount from list you would need.", "",
        "| # | Address | City | Price | Sqft | Bd | Rent (p25-p75) | Cushion | Cash flow | Cap rate | Stress | Price where cash flow = 0 (vs list) | HOA | Tax % | Listed | Flags | Link |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for i, c in enumerate(shortlist, 1):
        lines.append(
            f"| {i} | {c['address']} | {c['city']} | ${c['price']:,.0f} | {c['sqft']:,.0f} | {c['beds']:.0f} | "
            f"${c['estimated_monthly_rent']:,.0f} ({c['rent_low']:,}-{c['rent_high']:,}) | {c['rent_cushion_pct']:+.1f}% | {money(c['monthly_cash_flow'])} | {c['cap_rate_pct']:.1f}% | {money(c['stress_cash_flow'])} | "
            f"${c['breakeven_price']:,.0f} ({-c['discount_needed_pct']:+.0f}%) | ${c['hoa_monthly']:.0f} | {c['tax_rate_pct']:.2f} ({c['tax_source']}) | "
            f"{days_listed(c['list_date'])}d{cut_text(c)} | {flag_text(c)} | [listing]({c['url']}) |")
    path.write_text("\n".join(lines) + "\n")


def render_html(shortlist, funnel, cfg, review_text=None):
    """Email-friendly HTML (inline styles, no external CSS). The table is wide on purpose and scrolls sideways."""
    a, s = cfg["assumptions"], cfg["stress"]
    e = html.escape
    cell = "padding:10px 14px;border-bottom:1px solid #ddd;vertical-align:top;white-space:nowrap;"
    columns = ("#", "Home", "Price", "Bd / sqft", "Rent (p25-p75)", "Cash flow", "Cap rate", "Stress", "Zero cash-flow price", "Listed", "Flags")
    head = "".join(f'<th style="{cell}text-align:left;background:#f3f3f3;">{h}</th>' for h in columns)
    rows = []
    for i, c in enumerate(shortlist, 1):
        rows.append(
            f'<tr><td style="{cell}">{i}</td>'
            f'<td style="{cell}"><a href="{e(c["url"])}">{e(c["address"])}</a><br>{e(c["city"])}</td>'
            f'<td style="{cell}">${c["price"]:,.0f}</td>'
            f'<td style="{cell}">{c["beds"]:.0f} / {c["sqft"]:,.0f}</td>'
            f'<td style="{cell}">${c["estimated_monthly_rent"]:,.0f}<br><small>{c["rent_low"]:,}-{c["rent_high"]:,}</small></td>'
            f'<td style="{cell}">{money(c["monthly_cash_flow"])}</td>'
            f'<td style="{cell}">{c["cap_rate_pct"]:.1f}%</td>'
            f'<td style="{cell}">{money(c["stress_cash_flow"])}</td>'
            f'<td style="{cell}">${c["breakeven_price"]:,.0f}<br><small>{-c["discount_needed_pct"]:+.0f}% vs list</small></td>'
            f'<td style="{cell}">{days_listed(c["list_date"])}d{e(cut_text(c))}</td>'
            f'<td style="{cell}">{e(flag_text(c))}</td></tr>')
    review = ""
    if review_text:
        review = f'<h3>Review notes</h3><div style="white-space:pre-wrap;font-size:16px;line-height:1.5;max-width:900px;">{e(review_text)}</div>'
    note = "font-size:15px;line-height:1.5;max-width:900px;"
    return (
        '<div style="font-family:-apple-system,Segoe UI,Arial,sans-serif;font-size:16px;color:#222;">'
        f'<h2>Deal screen, {datetime.date.today().isoformat()}</h2>'
        f'<p style="{note}">{e(funnel)}</p>'
        f'<p style="{note}"><b>Base case:</b> {a["down_payment_pct"]:.0f}% down, {a["interest_rate_pct"]}% / {a["loan_term_years"]}yr, '
        f'vacancy {a["vacancy_rate_pct"]}%, maintenance {a["maintenance_rate_pct"]}% of rent, self-managed.<br>'
        f'<b>Stress:</b> same house with rent at the 25th percentile of the rent model, vacancy raised to {s["vacancy_rate_pct"]}%, '
        f'and a {s["management_rate_pct"]}% property manager added. Maintenance stays {a["maintenance_rate_pct"]}% of rent. '
        'Ranked by rent cushion; rent has ~10% typical error, so close ranks are not meaningfully different. Scroll the table sideways for all columns.</p>'
        f'<div style="overflow-x:auto;-webkit-overflow-scrolling:touch;">'
        f'<table style="border-collapse:collapse;font-size:15px;min-width:1250px;"><tr>{head}</tr>{"".join(rows)}</table></div>{review}</div>')
