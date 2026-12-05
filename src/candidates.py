import datetime
import re
import statistics


PROPERTY_TYPE_LABELS = {
    1: "Other/Unknown",
    3: "Condo/Co-op",
    4: "Multi-Family (2-4 unit)",
    5: "Multi-Family (5+ unit)",
    6: "Single Family Residential",
    7: "Ranch",
    8: "Vacant Land",
    10: "Mobile/Manufactured",
    12: "Moorage",
    13: "Townhouse",
}


def _to_number(value):
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def parse_listing(raw):
    """Flatten one RealtyAPI (Redfin) searchResults entry into a plain dict."""
    home = raw["homeData"]
    addr = home.get("addressInfo", {})

    price = _to_number(home.get("priceInfo", {}).get("amount"))
    sqft = _to_number(home.get("sqftInfo", {}).get("amount"))
    year_built = home.get("yearBuilt", {}).get("yearBuilt")
    price_per_sqft = round(price / sqft, 2) if price and sqft else None

    return {
        "property_id": home.get("propertyId"),
        "listing_id": home.get("listingId"),
        "address": addr.get("formattedStreetLine"),
        "city": addr.get("city"),
        "state": addr.get("state"),
        "zip": addr.get("zip"),
        "price": price,
        "sqft": sqft,
        "price_per_sqft": price_per_sqft,
        "year_built": year_built,
        "beds": home.get("beds"),
        "baths": home.get("bathInfo", {}).get("computedTotalBaths"),
        "property_type": PROPERTY_TYPE_LABELS.get(home.get("propertyType"), "Unknown"),
        "days_on_market": home.get("daysOnMarket", {}).get("daysOnMarket"),
        "hoa_monthly": _to_number(home.get("hoaDues", {}).get("amount")) or 0,
        "url": home.get("url"),
    }


def _midpoint(low, high):
    if low is None or high is None:
        return None
    return (low + high) / 2


def parse_rent_comp(raw):
    """Flatten one RealtyAPI (Realtor.com) rental searchResults entry into a plain dict.

    This provider reports price/sqft as a min/max range (equal to each other for a single
    unit, a real spread for an apartment community), with the singular fields left null.
    """
    price = _to_number(raw.get("list_price"))
    if price is None:
        price = _midpoint(_to_number(raw.get("list_price_min")), _to_number(raw.get("list_price_max")))
    sqft = _to_number(raw.get("sqft"))
    if sqft is None:
        sqft = _midpoint(_to_number(raw.get("sqft_min")), _to_number(raw.get("sqft_max")))
    price_per_sqft = round(price / sqft, 2) if price and sqft else None
    addr = raw.get("address", {})

    return {
        "property_id": raw.get("property_id"),
        "listing_id": raw.get("listing_id"),
        "address": addr.get("line"),
        "city": addr.get("city"),
        "state": addr.get("state_code"),
        "zip": addr.get("postal_code"),
        "county": raw.get("county"),
        "price": price,
        "sqft": sqft,
        "price_per_sqft": price_per_sqft,
        "beds": _to_number(raw.get("beds")) if raw.get("beds") is not None else _midpoint(_to_number(raw.get("beds_min")), _to_number(raw.get("beds_max"))),
        "baths": _to_number(raw.get("baths")) if raw.get("baths") is not None else _midpoint(_to_number(raw.get("baths_min")), _to_number(raw.get("baths_max"))),
        "realtor_estimate": _to_number(raw.get("estimate")),
        "year_built": raw.get("year_built"),
        "property_type": raw.get("property_type"),
        "lat": addr.get("latitude"),
        "lon": addr.get("longitude"),
    }


HREF_CITY_RE = re.compile(r"_([A-Za-z-]+)_[A-Z]{2}_\d{5}_M")


def city_from_href(href):
    """The listing URL's city agrees with its zip, while address.city is often a mailing city (e.g. 'Weston' for Celina's 75009)."""
    m = HREF_CITY_RE.search(href or "")
    return m.group(1).replace("-", " ") if m else None


def parse_sale_listing(raw):
    """Flatten one RealtyAPI (Realtor.com) for-sale searchResults entry."""
    addr = raw.get("address", {})
    price = _to_number(raw.get("list_price"))
    sqft = _to_number(raw.get("sqft"))
    return {
        "property_id": raw.get("property_id"),
        "listing_id": raw.get("listing_id"),
        "address": addr.get("line"),
        "city": city_from_href(raw.get("href")) or addr.get("city"),
        "address_city": addr.get("city"),
        "zip": addr.get("postal_code"),
        "county": raw.get("county"),
        "price": price,
        "sqft": sqft,
        "price_per_sqft": round(price / sqft, 2) if price and sqft else None,
        "beds": _to_number(raw.get("beds")),
        "baths": _to_number(raw.get("baths")),
        "lat": addr.get("latitude"),
        "lon": addr.get("longitude"),
        "lot_sqft": _to_number(raw.get("lot_sqft")),
        "year_built": raw.get("year_built"),
        "property_type": raw.get("property_type"),
        "list_date": raw.get("list_date"),
        "price_reduced_amount": raw.get("price_reduced_amount"),
        "realtor_estimate": _to_number(raw.get("estimate")),
        "description": raw.get("description_text") or "",
        "url": raw.get("href"),
        "is_new_construction": bool((raw.get("flags") or {}).get("is_new_construction")) or raw.get("source_type") == "new_home",
        "is_foreclosure": bool((raw.get("flags") or {}).get("is_foreclosure")),
        "has_specials": bool(raw.get("has_specials")),
        **description_flags(raw.get("description_text") or ""),
    }


MUD_PID_RE = re.compile(r"\b(mud(?![ -]?rooms?\b)|pid|pud|municipal utility district|public improvement district)\b", re.I)  # not "mud room"
NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8}
BEDROOM_RE = re.compile(r"\b(\d{1,2}|one|two|three|four|five|six|seven|eight)[\s-]*(?:bed(?:room)?s?|br)\b", re.I)
MOTIVATED_RE = re.compile(r"motivated seller|must sell|priced to sell|bring (?:all )?offers", re.I)
INCENTIVE_RE = re.compile(r"rate buy|buy-?down|concession|incentive|seller credit|(?:paid|pay|help with|towards?|credit for) (?:buyer'?s? )?closing cost|closing cost (?:credit|assistance|contribution)|special financing|preferred lender|refi", re.I)
REO_RE = re.compile(r"veterans affairs|vrmproperties|homepath|fannie mae|freddie mac|homesteps|bank[- ]owned|\breo\b|short sale|hud home|sold as[- ]is", re.I)
TENANT_RE = re.compile(r"tenant|currently leased|lease in place|leased (until|through)|voucher|investor special", re.I)


def description_bedroom_count(description):
    """The largest 'N bedrooms' count stated in the text, or None. Ordinals like '5th bedroom' are ignored on purpose, since they
    are how listings dress an office up as a bedroom."""
    counts = [NUMBER_WORDS.get(m.group(1).lower()) or int(m.group(1)) for m in BEDROOM_RE.finditer(description or "")]
    return max(counts) if counts else None


def description_flags(description):
    """Things in the free text that change the economics but are invisible to the numeric fields."""
    return {
        "mud_pid_mentioned": bool(MUD_PID_RE.search(description)),
        "tenant_occupied": bool(TENANT_RE.search(description)),
        "incentives_mentioned": bool(INCENTIVE_RE.search(description)),
        "reo_or_as_is": bool(REO_RE.search(description)),
        "motivated_seller": bool(MOTIVATED_RE.search(description)),
    }


DEFAULT_SQFT_PER_BED = 456  # median total sqft per bedroom of the 12 duplexes that report a size


def impute_duplex_sqft(listings, max_units=2):
    """Most duplex listings carry no square footage, which would drop them at the first screen. Give them the size typical of duplexes with
    the same bedroom count (median sqft per bedroom among those that do report it, 456 when too few do) so the rent model prices them like
    any other home. Marks `sqft_imputed`. With `max_units` above 2 the same applies to triplexes and fourplexes."""
    small = [l for l in listings if l.get("property_type") == "multi_family" and l.get("beds") and is_small_multi(l, max_units)]
    reported = [l["sqft"] / l["beds"] for l in small if l.get("sqft")]
    per_bed = statistics.median(reported) if len(reported) >= 5 else DEFAULT_SQFT_PER_BED
    for l in small:
        if not l.get("sqft"):
            l["sqft"], l["sqft_imputed"] = round(per_bed * l["beds"]), True
    return listings


VALUE_TRUST_RANGE = (0.8, 1.25)


def rent_model_input(listing):
    """The listing as the rent model should see it, plus where its value came from. The Realtor value estimate is trusted only for resale
    homes whose estimate sits within 0.8-1.25x list price (it tracks list price within that band for ~90% of homes); new builds, missing
    estimates and wild ones fall back to list price, since a $425k estimate on a $265k new build would otherwise inflate the rent by 5%."""
    estimate = listing.get("realtor_estimate")
    lo, hi = VALUE_TRUST_RANGE
    if estimate and not listing.get("is_new_construction") and lo <= estimate / listing["price"] <= hi:
        return listing, "estimate"
    return {**listing, "realtor_estimate": listing["price"]}, "list price"


MULTI_UNIT_TERMS = ("triplex", "fourplex", "quadplex", "4-plex", "3-plex", "quad ", "four unit", "4 unit", "three unit", "3 unit", "apartment")


def is_duplex(listing):
    desc = listing["description"].lower()
    return "duplex" in desc and not any(t in desc for t in MULTI_UNIT_TERMS)


UNIT_PATTERNS = ((4, re.compile(r"fourplex|quadplex|4-plex|\bquad\b|\b(?:four|4)[- ]units?\b", re.I)),
                 (3, re.compile(r"triplex|3-plex|\b(?:three|3)[- ]units?\b", re.I)),
                 (2, re.compile(r"duplex|\b(?:two|2)[- ]units?\b|up/down|side[- ]by[- ]side", re.I)))


def unit_count(listing):
    """Units in a multi-family listing from its description (the largest count it names), 1 for anything else, None when the text never says.
    Search results carry no unit count, so the text is all there is before a detail call."""
    if listing.get("property_type") != "multi_family":
        return 1
    return next((n for n, pattern in UNIT_PATTERNS if pattern.search(listing.get("description") or "")), None)


TYPE_NAMES = {"single_family": "Single family", "townhomes": "Townhouse", "condos": "Condo", "condo_townhome_rowhome_coop": "Condo/townhouse"}
UNIT_NAMES = {2: "Duplex", 3: "Triplex", 4: "Fourplex"}


def type_label(listing):
    """'Single family', 'Duplex', 'Triplex', 'Fourplex', 'Townhouse'...; 'Multi-family' when the listing never says how many units."""
    kind = listing.get("property_type")
    if kind == "multi_family":
        return UNIT_NAMES.get(listing.get("units") or unit_count(listing), "Multi-family")
    return TYPE_NAMES.get(kind, (kind or "home").replace("_", " ").capitalize())


def is_small_multi(listing, max_units=2):
    """A multi-family listing we can underwrite: a duplex by the original strict test when `max_units` is 2 (Dallas), otherwise any building
    whose description names 2 to `max_units` units (Pittsburgh's stock is full of up/down duplexes, triplexes and fourplexes)."""
    if max_units <= 2:
        return is_duplex(listing)
    n = unit_count(listing)
    return n is not None and 2 <= n <= max_units


def implausibly_cheap(listings, ratio=0.55, min_zip_homes=5):
    """property_ids priced below `ratio` of their ZIP's median price per square foot (the corridor-wide median when the ZIP has fewer than
    `min_zip_homes` homes). These are price errors, placeholder prices or distressed sales, not bargains: of 3,257 homes only 15 fell below
    $100/sqft against a $170 median, and they included a $1,850 price and $62/sqft new builds."""
    per_sqft = {l["property_id"]: l["price"] / l["sqft"] for l in listings if l.get("price") and l.get("sqft")}
    if not per_sqft:
        return set()
    overall = statistics.median(per_sqft.values())
    by_zip = {}
    for l in listings:
        if l["property_id"] in per_sqft:
            by_zip.setdefault(l.get("zip"), []).append(per_sqft[l["property_id"]])
    medians = {z: statistics.median(v) for z, v in by_zip.items() if len(v) >= min_zip_homes}
    zip_of = {l["property_id"]: l.get("zip") for l in listings}
    return {pid for pid, v in per_sqft.items() if v < ratio * medians.get(zip_of[pid], overall)}


def screen_listing(listing, *, max_price, min_year_built, exclude_patterns, min_beds=None, allowed_cities=None, max_year_built=None, this_year=2026, cheap_ids=(), exclude_foreclosures=False,
                   allowed_types=("single_family", "multi_family"), min_price=None, allowed_zips=None, max_units=2):
    """Return None if the listing is a plausible rentable candidate, else a short reason string. `allowed_zips` replaces the city check where
    one city name covers the whole market (every home inside Pittsburgh is 'Pittsburgh')."""
    if listing["price"] is None or listing["sqft"] is None:
        return "missing_price_or_sqft"
    if listing.get("property_id") in cheap_ids:
        return "implausibly_cheap"
    if exclude_foreclosures and listing.get("is_foreclosure"):
        return "foreclosure"          # the listed price is an opening bid on a sale nobody can inspect, not a price you would pay
    if allowed_cities is not None and (listing["city"] or "").lower() not in allowed_cities:
        return "outside_corridor"
    if allowed_zips is not None and listing.get("zip") not in allowed_zips:
        return "outside_zips"
    if not listing["beds"]:
        return "no_beds"
    if listing["price"] > max_price:
        return "over_price"
    if min_price is not None and listing["price"] < min_price:
        return "under_price"
    if listing["year_built"] is None or listing["year_built"] < min_year_built:
        return "year_built"
    if max_year_built is not None and listing["year_built"] > max_year_built:
        return "year_built"
    if listing["year_built"] > this_year:
        return "future_year_built"
    if listing["property_type"] == "multi_family" and not is_small_multi(listing, max_units):
        return "multi_family_not_duplex" if max_units <= 2 else "multi_family_units"
    if listing["property_type"] not in allowed_types:
        return f"type_{listing['property_type']}"
    if min_beds is not None and (listing["beds"] or 0) < min_beds:
        return "min_beds"
    desc = listing["description"].lower()
    for pattern in exclude_patterns:
        if pattern in desc:
            return f"pattern:{pattern}"
    return None


def filter_candidates(listings, *, max_price=None, min_year_built=None, exclude_property_types=("Vacant Land",)):
    """Drop listings missing the data we need to rank, or outside the requested filters.

    The API's own maxPrice/minYearBuilt filters aren't fully reliable (land listings and
    some new-construction records slip through), so we re-check locally.
    """
    out = []
    for listing in listings:
        if listing["price_per_sqft"] is None:
            continue
        if listing["property_type"] in exclude_property_types:
            continue
        if max_price is not None and (listing["price"] is None or listing["price"] > max_price):
            continue
        if min_year_built is not None and (listing["year_built"] is None or listing["year_built"] < min_year_built):
            continue
        out.append(listing)
    return out


def rank_by_price_per_sqft(listings, top_n=200, descending=False):
    ranked = sorted(listings, key=lambda listing: listing["price_per_sqft"], reverse=descending)
    return ranked[:top_n]


def extract_detail_facts(detail_json):
    """Pull monthly HOA and a tax rate (% of assessed value) out of a Realtor /details/byid response.

    Tax rate is bill / assessment rather than bill / price, so it can be applied to the purchase price
    to approximate the bill after the county reassesses at sale. Missing pieces come back as None.
    """
    detail = detail_json.get("detail", detail_json)
    hoa = _to_number(detail.get("hoa_fee"))
    tax_rate = None
    for entry in sorted(detail.get("tax_history") or [], key=lambda e: e.get("year") or 0, reverse=True):
        tax, assessed = _to_number(entry.get("tax")), _to_number((entry.get("assessment") or {}).get("total"))
        if tax and assessed:
            tax_rate = round(tax / assessed * 100, 3)
            break
    return {"hoa_monthly": hoa, "tax_rate_pct": tax_rate, "annual_tax": annual_tax_amount(detail), "in_place_rent": in_place_rent(detail),
            "units": detail_units(detail), **history_facts(detail)}


UNIT_RENT_RE = re.compile(r"Unit \d+ Total Actual Rent:\s*\$?([\d,.]+)")
UNITS_RE = re.compile(r"Number of Units:\s*(\d+)")


def detail_units(detail):
    """The MLS 'Number of Units', which beats the count read from the description (133-135 Bausman: '3-unit plus a studio' is 4)."""
    texts = [t for section in detail.get("details_sections") or [] for t in section.get("text") or []]
    return next((int(m.group(1)) for t in texts for m in [UNITS_RE.search(t)] if m), None)


def in_place_rent(detail):
    """Monthly rent on the current leases of a multi-unit listing (MLS 'Unit N Total Actual Rent'), only when every unit reports one:
    a partly vacant building's rent roll would understate it."""
    texts = [t for section in detail.get("details_sections") or [] for t in section.get("text") or []]
    rents = [_to_number(m.group(1).replace(",", "")) for t in texts for m in [UNIT_RENT_RE.search(t)] if m]
    units = detail_units(detail)
    rents = [r for r in rents if r]
    return sum(rents) if rents and units and len(rents) == units else None


ANNUAL_TAX_RE = re.compile(r"Annual Tax Amount:\s*\$?([\d,.]+)")


def annual_tax_amount(detail):
    """The listing's stated yearly tax bill (MLS 'Annual Tax Amount'), for markets whose details carry no tax history (Pittsburgh)."""
    for section in detail.get("details_sections") or []:
        for text in section.get("text") or []:
            m = ANNUAL_TAX_RE.search(text)
            if m:
                return _to_number(m.group(1).replace(",", ""))
    return None


def tax_rate_from_facts(facts, price, rules):
    """Tax rate (percent) to apply to the price. Texas reassesses at sale, so the bill/assessment rate is applied to the price. Where the
    assessment does not follow the sale (Allegheny County still uses 2012 values), `rules["bill_carries_over"]` keeps the current bill instead,
    expressed as a share of the price."""
    if rules.get("bill_carries_over"):
        return round(facts["annual_tax"] / price * 100, 3) if facts.get("annual_tax") and price else None
    return facts["tax_rate_pct"]


def history_facts(detail, window_days=540):
    """What the listing's own date hides: the first time this home was listed within `window_days`, the highest list price in that window,
    and the latest county assessment (a bill built on it can exceed the modelled tax when it is far above the price)."""
    today = datetime.date.today()
    listed = [(e["date"][:10], _to_number(e.get("price"))) for e in detail.get("property_history") or []
              if e.get("date") and e.get("event_name") in ("Listed", "Price Changed", "Relisted") and _to_number(e.get("price"))
              and (today - datetime.date.fromisoformat(e["date"][:10])).days <= window_days]
    assessed = None
    for entry in sorted(detail.get("tax_history") or [], key=lambda e: e.get("year") or 0, reverse=True):
        assessed = _to_number((entry.get("assessment") or {}).get("total"))
        if assessed:
            break
    return {"first_listed": min((d for d, _ in listed), default=None), "peak_price": max((p for _, p in listed), default=None), "assessed_value": assessed}
