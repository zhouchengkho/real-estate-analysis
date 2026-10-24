import re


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
        "has_specials": bool(raw.get("has_specials")),
        **description_flags(raw.get("description_text") or ""),
    }


MUD_PID_RE = re.compile(r"\b(mud|pid|pud|municipal utility district|public improvement district)\b", re.I)
NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8}
BEDROOM_RE = re.compile(r"\b(\d{1,2}|one|two|three|four|five|six|seven|eight)[\s-]*(?:bed(?:room)?s?|br)\b", re.I)
MOTIVATED_RE = re.compile(r"motivated seller|must sell|priced to sell|bring (?:all )?offers", re.I)
INCENTIVE_RE = re.compile(r"rate buy|buy-?down|concession|incentive|seller credit|closing cost|special financing|preferred lender|refi", re.I)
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
        "motivated_seller": bool(MOTIVATED_RE.search(description)),
    }


def collapse_clones(listings):
    """Builders list many identical homes (same city, beds, sqft, price). Keep one and record how many there were."""
    groups = {}
    for listing in listings:
        key = (listing["city"], listing["beds"], listing["sqft"], listing["price"])
        if key in groups:
            groups[key]["clone_count"] += 1
        else:
            groups[key] = {**listing, "clone_count": 1}
    return list(groups.values())


def collapse_same_plan(listings):
    """Keep the first (best-ranked) listing of each builder floor plan, so one builder's inventory can't fill the shortlist."""
    groups = {}
    for listing in listings:
        key = (listing["city"], listing["beds"], listing["description"][:60].lower())
        if key in groups:
            groups[key]["same_plan_count"] += 1
        else:
            groups[key] = {**listing, "same_plan_count": 1}
    return list(groups.values())


MULTI_UNIT_TERMS = ("triplex", "fourplex", "quadplex", "4-plex", "3-plex", "quad ", "four unit", "4 unit", "three unit", "3 unit", "apartment")


def is_duplex(listing):
    desc = listing["description"].lower()
    return "duplex" in desc and not any(t in desc for t in MULTI_UNIT_TERMS)


def screen_listing(listing, *, max_price, min_year_built, exclude_patterns, min_beds=None, allowed_cities=None, max_year_built=None, this_year=2026):
    """Return None if the listing is a plausible rentable candidate, else a short reason string."""
    if listing["price"] is None or listing["sqft"] is None:
        return "missing_price_or_sqft"
    if allowed_cities is not None and (listing["city"] or "").lower() not in allowed_cities:
        return "outside_corridor"
    if not listing["beds"]:
        return "no_beds"
    if listing["price"] > max_price:
        return "over_price"
    if listing["year_built"] is None or listing["year_built"] < min_year_built:
        return "year_built"
    if max_year_built is not None and listing["year_built"] > max_year_built:
        return "year_built"
    if listing["year_built"] > this_year:
        return "future_year_built"
    if listing["property_type"] == "multi_family" and not is_duplex(listing):
        return "multi_family_not_duplex"
    if listing["property_type"] not in ("single_family", "multi_family"):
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
    return {"hoa_monthly": hoa, "tax_rate_pct": tax_rate}
