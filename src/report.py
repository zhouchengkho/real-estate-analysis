import datetime
import html

from src.financials import describe_management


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
        f"maintenance {a['maintenance_rate_pct']}%, management fee {describe_management(a)} in every case, insurance {a['home_insurance_rate_pct']}% of price. "
        f"Worst case: the rent model's 25th-percentile rent and vacancy {s['vacancy_rate_pct']}%.", "",
        "Ranked by rent cushion (estimated rent vs the rent needed to break even), which does not favour expensive houses the way raw dollars of cash flow do. "
        "Rent comes from a regression on asking-rent comps (about 10% typical error), so ranks close together are not meaningfully different. "
        "'Price where cash flow = 0' is the most you could pay and still break even in the base case; a negative percentage is the discount from list you would need.", "",
        "| # | Address | City | Price | Sqft | Bd | Rent (p25-p75) | Cushion | Cash flow | Cap rate | Worst case | Price where cash flow = 0 (vs list) | HOA | Tax % | Listed | Flags | Link |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for i, c in enumerate(shortlist, 1):
        lines.append(
            f"| {i} | {c['address']} | {c['city']} | ${c['price']:,.0f} | {c['sqft']:,.0f} | {c['beds']:.0f} | "
            f"${c['estimated_monthly_rent']:,.0f} ({c['rent_low']:,}-{c['rent_high']:,}) | {c['rent_cushion_pct']:+.1f}% | {money(c['monthly_cash_flow'])} | {c['cap_rate_pct']:.1f}% | {money(c['stress_cash_flow'])} | "
            f"${c['breakeven_price']:,.0f} ({-c['discount_needed_pct']:+.0f}%) | ${c['hoa_monthly']:.0f} | {c['tax_rate_pct']:.2f} ({c['tax_source']}) | "
            f"{days_listed(c['list_date'])}d{cut_text(c)} | {flag_text(c)} | [listing]({c['url']}) |")
    path.write_text("\n".join(lines) + "\n")


WORST_CASE_TEXT = (
    "<b>Worst case</b> is the same house with rent at the 25th percentile of the rent model and vacancy raised to {vacancy}%. "
    "Both cases include the {fee} management fee and {maint}% maintenance. It is a pessimistic case, not a disaster: "
    "it assumes no major repairs and no long vacancy."
)


def _metric(label, value, sub=""):
    sub_html = f'<div style="font-size:14px;color:#777;">{sub}</div>' if sub else ""
    return (f'<div style="display:inline-block;width:47%;min-width:150px;vertical-align:top;margin:0 0 12px 0;">'
            f'<div style="font-size:14px;color:#777;">{label}</div>'
            f'<div style="font-size:21px;font-weight:600;">{value}</div>{sub_html}</div>')


def _card(i, c):
    e = html.escape
    flags = f'<div style="font-size:15px;color:#555;margin-top:2px;">{e(flag_text(c))}</div>' if flag_text(c) else ""
    tax_note = "assumed" if c["tax_source"] != "actual" else "actual"
    metrics = "".join((
        _metric("Cash flow / mo", money(c["monthly_cash_flow"])),
        _metric("Cap rate", f'{c["cap_rate_pct"]:.1f}%'),
        _metric("Worst case / mo", money(c["stress_cash_flow"])),
        _metric("Zero cash-flow price", f'${c["breakeven_price"]:,.0f}', f'{-c["discount_needed_pct"]:+.0f}% vs list'),
        _metric("Est. rent / mo", f'${c["estimated_monthly_rent"]:,.0f}', f'range {c["rent_low"]:,}-{c["rent_high"]:,}'),
        _metric("HOA / tax", f'${c["hoa_monthly"]:.0f} / {c["tax_rate_pct"]:.2f}%', f"tax {tax_note}"),
    ))
    return (
        '<div style="border:1px solid #ccc;border-radius:12px;padding:16px 18px;margin:0 0 16px 0;max-width:640px;">'
        f'<div style="font-size:15px;color:#777;">#{i} &middot; {e(c["city"])}</div>'
        f'<div style="font-size:22px;font-weight:700;"><a href="{e(c["url"])}">{e(c["address"])}</a></div>'
        f'<div style="font-size:17px;margin:2px 0 12px 0;">${c["price"]:,.0f} &middot; {c["beds"]:.0f} bd &middot; {c["sqft"]:,.0f} sqft '
        f'&middot; listed {days_listed(c["list_date"])}d{e(cut_text(c))}</div>{metrics}{flags}</div>')


def _legend(funnel, cfg, extra=""):
    a, s = cfg["assumptions"], cfg["stress"]
    note = "font-size:17px;line-height:1.5;max-width:700px;"
    return (
        f'<p style="{note}">{html.escape(funnel)}</p>'
        f'<p style="{note}"><b>Base case:</b> {a["down_payment_pct"]:.0f}% down, {a["interest_rate_pct"]}% / {a["loan_term_years"]}yr, '
        f'vacancy {a["vacancy_rate_pct"]}%, maintenance {a["maintenance_rate_pct"]}% of rent, {describe_management(a)} management fee.<br>'
        + WORST_CASE_TEXT.format(vacancy=s["vacancy_rate_pct"], fee=describe_management(a), maint=a["maintenance_rate_pct"])
        + f' Ranked by rent cushion; rent has ~10% typical error, so close ranks are not meaningfully different.{extra}</p>')


def _review_html(review_text):
    if not review_text:
        return ""
    return f'<h3>Review notes</h3><div style="white-space:pre-wrap;font-size:17px;line-height:1.5;max-width:700px;">{html.escape(review_text)}</div>'


def render_html(shortlist, funnel, cfg, review_text=None):
    """Email body: one large card per home. Cards wrap to any screen width, unlike a wide table, which Gmail's phone app shrinks to fit."""
    cards = "".join(_card(i, c) for i, c in enumerate(shortlist, 1))
    return (
        '<div style="font-family:-apple-system,Segoe UI,Arial,sans-serif;font-size:17px;color:#222;">'
        f'<h2>Deal screen, {datetime.date.today().isoformat()}</h2>'
        + _legend(funnel, cfg, " The full comparison table is attached (open it in a browser to scroll sideways).")
        + cards + _review_html(review_text) + "</div>")


def render_table_page(shortlist, funnel, cfg, review_text=None):
    """Standalone HTML page with the wide comparison table, meant to be opened in a browser (attachment)."""
    e = html.escape
    cell = "padding:10px 14px;border-bottom:1px solid #ddd;vertical-align:top;white-space:nowrap;"
    columns = ("#", "Home", "City", "Price", "Bd", "Sqft", "Built", "Est. rent", "Rent p25-p75", "Cushion", "Cash flow", "Cap rate",
               "Worst case", "Zero cash-flow price", "vs list", "HOA", "Tax %", "Tax source", "Real tax/HOA checked", "Listed", "Price cut", "Flags")
    head = "".join(f'<th style="{cell}text-align:left;background:#f3f3f3;position:sticky;top:0;">{h}</th>' for h in columns)
    rows = []
    for i, c in enumerate(shortlist, 1):
        values = (i, f'<a href="{e(c["url"])}">{e(c["address"])}</a>', e(c["city"]), f'${c["price"]:,.0f}', f'{c["beds"]:.0f}', f'{c["sqft"]:,.0f}',
                  c["year_built"], f'${c["estimated_monthly_rent"]:,.0f}', f'{c["rent_low"]:,}-{c["rent_high"]:,}', f'{c["rent_cushion_pct"]:+.1f}%',
                  money(c["monthly_cash_flow"]), f'{c["cap_rate_pct"]:.1f}%', money(c["stress_cash_flow"]), f'${c["breakeven_price"]:,.0f}',
                  f'{-c["discount_needed_pct"]:+.0f}%', f'${c["hoa_monthly"]:.0f}', f'{c["tax_rate_pct"]:.2f}', e(c["tax_source"]), "yes" if c.get("checked") else "no (estimated)",
                  f'{days_listed(c["list_date"])}d', money(c["price_reduced_amount"]) if c.get("price_reduced_amount") else "", e(flag_text(c)))
        rows.append("<tr>" + "".join(f'<td style="{cell}">{v}</td>' for v in values) + "</tr>")
    return (
        '<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>Deal screen {datetime.date.today().isoformat()}</title></head>'
        '<body style="font-family:-apple-system,Segoe UI,Arial,sans-serif;font-size:16px;color:#222;margin:16px;">'
        f'<h2>Deal screen, {datetime.date.today().isoformat()}</h2>{_legend(funnel, cfg)}'
        '<p style="font-size:16px;max-width:700px;">This table lists the top '+str(len(shortlist))+' by cushion. Rent is only good to about 10%, so ranks past the first few are close to a tie. '
        'Rows marked "no (estimated)" use a guessed tax rate and HOA until checked.</p>'
        f'<div style="overflow-x:auto;"><table style="border-collapse:collapse;font-size:16px;min-width:2200px;"><tr>{head}</tr>{"".join(rows)}</table></div>'
        f'{_review_html(review_text)}</body></html>')
