import datetime
import html
import re

from src.financials import describe_insurance, describe_maintenance, describe_management
from src.candidates import type_label
from src.location import location_blurb


def days_listed(list_date):
    return (datetime.date.today() - datetime.date.fromisoformat(list_date[:10])).days if list_date else None


def flag_text(c):
    flags = []
    if c.get("is_new_construction"):
        flags.append("new build")
    if c.get("hoa_source") == "assumed" and c.get("hoa_monthly"):
        flags.append("HOA assumed")
    if c.get("mud_pid_mentioned"):
        flags.append("MUD/PID?")
    if c.get("tenant_occupied"):
        flags.append("tenant?")
    if c.get("neighbors"):
        flags.append(f"{len(c['neighbors'])} more for sale nearby")
    if c.get("has_specials") or c.get("incentives_mentioned"):
        flags.append("incentives")
    if c.get("reo_or_as_is"):
        flags.append("bank-owned/as-is?")
    return ", ".join(flags)


def cut_text(c):
    cut = c.get("price_reduced_amount")
    return f", cut ${cut:,.0f}" if cut else ""


def neighbors_text(c, limit=4):
    """One line naming the other homes for sale in this home's neighborhood (within the neighborhood radius, same school district)."""
    found = c.get("neighbors") or []
    if not found:
        return ""
    shown = ", ".join(f"{n['address']} (${n['price']:,.0f})" for n in found[:limit])
    more = f" and {len(found) - limit} more" if len(found) > limit else ""
    return f"{len(found)} other home{'s' if len(found) != 1 else ''} for sale in this neighborhood: {shown}{more}"


def rent_error_text(cfg):
    """Typical rent-model error, measured per market by cross-validation (`rent.typical_error_pct`; Dallas 9%, half within 7%)."""
    err = cfg.get("rent", {}).get("typical_error_pct", 9)
    return f"about {err:g}% typical error" + (" (half of homes within about 7%)" if err == 9 else "")


def money(x):
    return f"{'-' if x < 0 else ''}${abs(x):,.0f}"


def write_report(path, shortlist, funnel, cfg):
    a, s = cfg["assumptions"], cfg["stress"]
    lines = [
        f"# Deal screen, {datetime.date.today().isoformat()}", "",
        f"Corridor: {', '.join(c.split(',')[0] for c in cfg['cities'])}. Houses at or under ${cfg['filters']['max_price']:,}, built {cfg['filters']['min_year_built']} or later.", "",
        f"Funnel: {funnel}", "",
        f"Base case: {a['down_payment_pct']:.0f}% down, {a['interest_rate_pct']}% / {a['loan_term_years']}yr, {a['closing_cost_pct']}% closing, vacancy {a['vacancy_rate_pct']}%, "
        f"maintenance {describe_maintenance(a)}, management fee {describe_management(a)} in every case, insurance {describe_insurance(a)}. "
        f"Worst case: the rent model's 25th-percentile rent and vacancy {s['vacancy_rate_pct']}%.", "",
        "Ranked by cash-on-cash return (annual cash flow divided by the cash invested: down payment plus closing costs), which does not favour expensive houses the way raw dollars of cash flow do. "
        f"Rent comes from a regression on asking-rent comps ({rent_error_text(cfg)}; identical homes' asking rents differ by about 7% on their own), so ranks close together are not meaningfully different. "
        "'Price where cash flow = 0' is the most you could pay and still break even in the base case; a negative percentage is the discount from list you would need.", "",
        "| # | Address | City | Price | Sqft | Bd | Rent (p25-p75) | Cash-on-cash | Cash flow | Cap rate | Worst case | Price where cash flow = 0 (vs list) | HOA | Tax % | Property tax /mo | Insurance /mo | Listed | Flags | Link |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for i, c in enumerate(shortlist, 1):
        lines.append(
            f"| {i} | {c['address']} | {c['city']} | ${c['price']:,.0f} | {c['sqft']:,.0f} | {c['beds']:.0f} | "
            f"${c['estimated_monthly_rent']:,.0f} ({c['rent_low']:,}-{c['rent_high']:,}) | {c['cash_on_cash_pct']:+.1f}% | {money(c['monthly_cash_flow'])} | {c['cap_rate_pct']:.1f}% | {money(c['stress_cash_flow'])} | "
            f"${c['breakeven_price']:,.0f} ({-c['discount_needed_pct']:+.0f}%) | ${c['hoa_monthly']:.0f} | {c['tax_rate_pct']:.2f} ({c['tax_source']}) | {tax_metric(c)[0]} | {insurance_metric(c)[0]} | "
            f"{days_listed(c['list_date'])}d{cut_text(c)} | {flag_text(c)} | [listing]({c['url']}) |")
    path.write_text("\n".join(lines) + "\n")


WORST_CASE_TEXT = (
    "<b>Worst case</b> is the same house with rent at the 25th percentile of the rent model and vacancy raised to {vacancy}%. "
    "Both cases include the {fee} management fee and the same maintenance reserve ({maint}). It is a pessimistic case, not a disaster: "
    "it assumes no major repairs and no long vacancy."
)


def _metric(label, value, sub=""):
    sub_html = f'<div style="font-size:14px;color:#777;">{sub}</div>' if sub else ""
    return (f'<div style="display:inline-block;width:47%;min-width:150px;vertical-align:top;margin:0 0 12px 0;">'
            f'<div style="font-size:14px;color:#777;">{label}</div>'
            f'<div style="font-size:21px;font-weight:600;">{value}</div>{sub_html}</div>')


def tax_metric(c):
    """(value, note) for monthly property tax. Older runs lack the dollar field, so it is rebuilt from the rate."""
    monthly = c.get("monthly_tax")
    if monthly is None:
        monthly = c["price"] * c["tax_rate_pct"] / 100 / 12
    source = "actual rate" if c.get("tax_source") == "actual" else f"assumed ({c.get('tax_source', 'estimate')})"
    return f"${monthly:,.0f}", f"{c['tax_rate_pct']:.2f}% of price, {source}"


def insurance_metric(c):
    monthly = c.get("monthly_insurance")
    if monthly is None:
        return "n/a", ""
    return f"${monthly:,.0f}", f"{monthly * 12 / c['price'] * 100:.2f}% of price, estimated"


def _card(i, c):
    e = html.escape
    flags = f'<div style="font-size:15px;color:#555;margin-top:2px;">{e(flag_text(c))}</div>' if flag_text(c) else ""
    metrics = "".join((
        _metric("Cash-on-cash", f'{c["cash_on_cash_pct"]:+.1f}%', "rank is by this"),
        _metric("Cash flow / mo", money(c["monthly_cash_flow"])),
        _metric("Cap rate", f'{c["cap_rate_pct"]:.1f}%'),
        _metric("Worst case / mo", money(c["stress_cash_flow"])),
        _metric("Est. rent / mo", f'${c["estimated_monthly_rent"]:,.0f}', f'range {c["rent_low"]:,}-{c["rent_high"]:,}'),
        _metric("Property tax / mo", *tax_metric(c)),
        _metric("Insurance / mo", *insurance_metric(c)),
        _metric("HOA / mo", f'${c["hoa_monthly"]:.0f}', f'{c.get("hoa_source", "assumed")}'),
    ))
    nearby = neighbors_text(c)
    nearby_html = f'<div style="font-size:15px;color:#555;margin-top:2px;"><b>Same neighborhood:</b> {e(nearby)}</div>' if nearby else ""
    blurb = location_blurb(c)
    place = f'<div style="font-size:15px;color:#555;margin-top:2px;"><b>Location:</b> {e(blurb)}</div>' if blurb else ""
    return (
        '<div style="border:1px solid #ccc;border-radius:12px;padding:16px 18px;margin:0 0 16px 0;max-width:640px;">'
        f'<div style="font-size:15px;color:#777;">#{i} &middot; <b>{e(type_label(c))}</b> &middot; {e(c["city"])}</div>'
        f'<div style="font-size:22px;font-weight:700;"><a href="{e(c["url"])}">{e(c["address"])}</a></div>'
        f'<div style="font-size:17px;margin:2px 0 12px 0;">${c["price"]:,.0f} &middot; {c["beds"]:.0f} bd &middot; {c["sqft"]:,.0f} sqft &middot; built {c["year_built"]} '
        f'&middot; listed {days_listed(c["list_date"])}d{e(cut_text(c))}</div>{metrics}{place}{nearby_html}{flags}</div>')


def _legend(funnel, cfg, extra=""):
    a, s = cfg["assumptions"], cfg["stress"]
    note = "font-size:17px;line-height:1.5;max-width:700px;"
    return (
        f'<p style="{note}">{html.escape(funnel)}</p>'
        f'<p style="{note}"><b>Base case:</b> {a["down_payment_pct"]:.0f}% down, {a["interest_rate_pct"]}% / {a["loan_term_years"]}yr, '
        f'vacancy {a["vacancy_rate_pct"]}%, maintenance {describe_maintenance(a)}, {describe_management(a)} management fee.<br>'
        + WORST_CASE_TEXT.format(vacancy=s["vacancy_rate_pct"], fee=describe_management(a), maint=describe_maintenance(a))
        + f' Ranked by cash-on-cash return (annual cash flow divided by the down payment plus closing costs); rent has {rent_error_text(cfg)}, so close ranks are not meaningfully different.{extra}</p>')


def _review_html(review_text):
    if not review_text:
        return ""
    return f'<h3>Review notes</h3><div style="white-space:pre-wrap;font-size:17px;line-height:1.5;max-width:700px;">{html.escape(review_text)}</div>'


def _requested_html(requested, cfg):
    if not requested:
        return ""
    from src.breakdown import render_breakdown_html
    return ('<h3>Requested breakdowns</h3>' + "".join(render_breakdown_html(c, cfg) for c in requested)
            + '<p style="font-size:15px;color:#555;max-width:700px;">To change any of these numbers, open the attached deal-explorer.html in a browser.</p>')


PIN_BLUE, PIN_ORANGE = (31, 94, 168), (214, 90, 0)


def map_pins(shortlist, requested):
    """[(number, home, requested)]: the shortlist numbered by rank like its cards, then requested homes not on it. Homes without a location are skipped."""
    on_list = {c.get("property_id") for c in shortlist}
    homes = [(c, False) for c in shortlist] + [(c, True) for c in requested if c.get("property_id") not in on_list]
    return [(n, c, req) for n, (c, req) in enumerate(homes, 1) if c.get("lat") and c.get("lon")]


STREET_WORDS = re.compile(r"^[\d\-\s]+|\b(N|S|E|W|Ave|Avenue|St|Street|Rd|Road|Dr|Drive|Way|Ln|Lane|Blvd|Ct|Pl|Ter|Unit\b.*)\b\.?", re.I)


def short_street(address):
    """'1839 Realty Ave' -> 'Realty', '16 E Meyers St' -> 'Meyers': the word a reader recognises on the map."""
    return " ".join(STREET_WORDS.sub("", address).split()) or address


def pin_label(n, c):
    return f"{n}: {short_street(c['address'])}"


def map_html(pins, src):
    """The map image plus a numbered key, so readers who do not know the neighborhoods can place each home."""
    from src.staticmap import CREDIT
    e = html.escape
    key = "".join(f'<div><b style="color:#{"%02x%02x%02x" % (PIN_ORANGE if req else PIN_BLUE)};">{n}</b> {e(c["address"])} &middot; {e(type_label(c))} &middot; '
                  f'{e(c["city"])}{" (requested)" if req else ""}</div>' for n, c, req in pins)
    return (f'<h3>Where they are</h3><img src="{src}" alt="Map of the homes" style="width:100%;max-width:640px;height:auto;border-radius:8px;display:block;">'
            f'<div style="font-size:12px;color:#888;margin:2px 0 8px 0;">{CREDIT}</div><div style="font-size:15px;line-height:1.6;max-width:700px;">{key}</div>')


def render_html(shortlist, funnel, cfg, review_text=None, requested=(), map_src=None):
    """Email body: one large card per home. Cards wrap to any screen width, unlike a wide table, which Gmail's phone app shrinks to fit.
    Homes the operator asked about get a line-by-line cash flow first. `map_src` (e.g. "cid:map.png") adds a map with numbered pins."""
    cards = "".join(_card(i, c) for i, c in enumerate(shortlist, 1))
    return (
        '<div style="font-family:-apple-system,Segoe UI,Arial,sans-serif;font-size:17px;color:#222;">'
        f'<h2>Deal screen, {datetime.date.today().isoformat()}</h2>'
        + _legend(funnel, cfg, " The full comparison table is attached (open it in a browser to scroll sideways), and so is deal-explorer.html, "
                  "where you can pick any home and drag its rent, price, rate, tax and other assumptions.")
        + (map_html(map_pins(shortlist, requested), map_src) if map_src else "") + _requested_html(requested, cfg) + cards + _review_html(review_text) + "</div>")


def render_table_page(shortlist, funnel, cfg, review_text=None):
    """Standalone HTML page with the wide comparison table, meant to be opened in a browser (attachment)."""
    e = html.escape
    cell = "padding:10px 14px;border-bottom:1px solid #ddd;vertical-align:top;white-space:nowrap;"
    columns = ("#", "Home", "Type", "City", "Price", "Bd", "Sqft", "Built", "Est. rent", "Rent p25-p75", "Cash-on-cash", "Cash flow", "Cap rate",
               "Worst case", "Zero cash-flow price", "vs list", "HOA", "Tax %", "Property tax /mo", "Insurance /mo", "Tax source", "Listed", "Price cut", "Flags", "Location", "Same neighborhood")
    head = "".join(f'<th style="{cell}text-align:left;background:#f3f3f3;position:sticky;top:0;">{h}</th>' for h in columns)
    rows = []
    for i, c in enumerate(shortlist, 1):
        values = (i, f'<a href="{e(c["url"])}">{e(c["address"])}</a>', type_label(c), e(c["city"]), f'${c["price"]:,.0f}', f'{c["beds"]:.0f}', f'{c["sqft"]:,.0f}',
                  c["year_built"], f'${c["estimated_monthly_rent"]:,.0f}', f'{c["rent_low"]:,}-{c["rent_high"]:,}', f'{c["cash_on_cash_pct"]:+.1f}%',
                  money(c["monthly_cash_flow"]), f'{c["cap_rate_pct"]:.1f}%', money(c["stress_cash_flow"]), f'${c["breakeven_price"]:,.0f}',
                  f'{-c["discount_needed_pct"]:+.0f}%', f'${c["hoa_monthly"]:.0f}', f'{c["tax_rate_pct"]:.2f}', tax_metric(c)[0], insurance_metric(c)[0], e(c["tax_source"]),
                  f'{days_listed(c["list_date"])}d', money(c["price_reduced_amount"]) if c.get("price_reduced_amount") else "", e(flag_text(c)), e(location_blurb(c)), e(neighbors_text(c, limit=8)))
        wide = f'style="{cell}white-space:normal;min-width:460px;"'
        rows.append("<tr>" + "".join(f'<td style="{cell}">{v}</td>' for v in values[:-2]) + f"<td {wide}>{values[-2]}</td><td {wide}>{values[-1]}</td></tr>")
    return (
        '<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>Deal screen {datetime.date.today().isoformat()}</title></head>'
        '<body style="font-family:-apple-system,Segoe UI,Arial,sans-serif;font-size:16px;color:#222;margin:16px;">'
        f'<h2>Deal screen, {datetime.date.today().isoformat()}</h2>{_legend(funnel, cfg)}'
        f'<div style="overflow-x:auto;"><table style="border-collapse:collapse;font-size:16px;min-width:3250px;"><tr>{head}</tr>{"".join(rows)}</table></div>'
        f'{_review_html(review_text)}</body></html>')
