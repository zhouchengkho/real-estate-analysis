import math
import statistics

MILES_PER_DEGREE_LAT = 69.0


def miles_between(lat1, lon1, lat2, lon2):
    """Equirectangular distance in miles; accurate to well under 1% at corridor scale."""
    dy = (lat2 - lat1) * MILES_PER_DEGREE_LAT
    dx = (lon2 - lon1) * MILES_PER_DEGREE_LAT * math.cos(math.radians((lat1 + lat2) / 2))
    return math.hypot(dx, dy)


def nearest_miles(points, lat, lon):
    return min(miles_between(lat, lon, p[0], p[1]) for p in points)


def count_within(points, lat, lon, miles):
    return sum(1 for p in points if miles_between(lat, lon, p[0], p[1]) <= miles)


def location_features(lat, lon, poi):
    """Distances in miles from a home to things people care about, from cached OpenStreetMap data (tools/fetch_poi.py).
    None when the home is outside the data's bounding box or the file is half-fetched: another market's file would give distances of 1,000 miles."""
    south, west, north, east = map(float, poi.get("bbox", "-90,-180,90,180").split(","))
    if not (south <= lat <= north and west <= lon <= east) or not all(poi.get(k) for k in ("hospitals", "supermarkets", "freeway", "junctions", "centers")):
        return None
    return {
        "hospital_mi": nearest_miles(poi["hospitals"], lat, lon),
        "supermarket_mi": nearest_miles(poi["supermarkets"], lat, lon),
        "supermarkets_2mi": count_within(poi["supermarkets"], lat, lon, 2.0),
        "freeway_mi": nearest_miles(poi["freeway"], lat, lon),
        "ramp_mi": nearest_miles(poi["junctions"], lat, lon),
        "center_mi": nearest_miles(poi["centers"], lat, lon),
    }


def quartile_span(values):
    """(25th, 75th percentile) of a list, for expressing a feature's effect as 'closest quarter versus farthest quarter'."""
    q = statistics.quantiles(values, n=4)
    return q[0], q[2]


def school_profile(detail, isd=None):
    """Nearest rated public elementary, middle and high school from a Realtor /details/byid record.

    With `isd` (the home's true school district from Census boundaries) the nearest rated school IN that district is used for each
    level, since the nearest school overall can belong to a neighbouring district (a Princeton ISD home had McKinney ISD schools nearby).
    Returns {"elementary": rating|None, "middle": ..., "high": ..., "score": weighted 0-10 or None, "district": ..., "in_district": bool}.
    The school nearest in the right district is a proxy for the attendance zone, which the data does not give.
    """
    from src.geo import same_district

    public = [s for s in detail.get("schools") or [] if s.get("funding_type") == "public" and s.get("rating") is not None]
    weights = {"elementary": 0.4, "middle": 0.3, "high": 0.3}
    picks, in_district = {}, True
    for level in weights:
        candidates = [s for s in public if level in (s.get("education_levels") or [])]
        local = [s for s in candidates if same_district(s.get("district"), isd)] if isd else candidates
        if isd and not local:
            in_district = False
        chosen = local or candidates
        picks[level] = min(chosen, key=lambda s: s["distance_in_miles"]) if chosen else None
    rated = [(weights[level], pick["rating"]) for level, pick in picks.items() if pick]
    districts = [pick["district"] for pick in picks.values() if pick and pick.get("district")]
    return {
        **{level: pick["rating"] if pick else None for level, pick in picks.items()},
        "score": sum(w * r for w, r in rated) / sum(w for w, _ in rated) if rated else None,
        "district": statistics.mode(districts) if districts else None,
        "in_district": in_district,
    }


def greedy_clusters(points, radius_miles):
    """Cover `points` (dicts with lat, lon, in priority order) with circles of `radius_miles`. Each cluster is centred on the
    highest-priority point not yet covered and takes every uncovered point within the radius. Returns [(center_point, members)]."""
    remaining = list(points)
    clusters = []
    while remaining:
        center = remaining[0]
        members = [p for p in remaining if miles_between(center["lat"], center["lon"], p["lat"], p["lon"]) <= radius_miles]
        clusters.append((center, members))
        remaining = [p for p in remaining if p not in members]
    return clusters


def extract_location_facts(detail_json, isd=None):
    """School profile and flood facts from a Realtor /details/byid response."""
    detail = detail_json.get("detail", detail_json)
    flood = (detail.get("local") or {}).get("flood") or {}
    return {"schools": school_profile(detail, isd), "flood_zone": ", ".join(flood.get("fema_zone") or []) or None,
            "flood_factor": flood.get("flood_factor_score")}


def _district_name(name):
    short = name.replace(" Independent School District", " ISD")
    return "McKinney" + short[len("Mckinney"):] if short.startswith("Mckinney") else short


def location_blurb(c):
    """One short sentence of location facts for a card. Informational only: location already shows up in the rent estimate."""
    parts = []
    schools = c.get("schools") or {}
    district = c.get("isd") or schools.get("district")
    if district:
        ratings = "/".join("-" if schools.get(level) is None else str(schools[level]) for level in ("elementary", "middle", "high"))
        text = f"{_district_name(district)}, nearest rated schools {ratings}" if schools else f"{_district_name(district)}"
        if schools and schools.get("in_district") is False:
            text += " (some levels from a neighbouring district)"
        parts.append(text)
    if c.get("incorporated") is False:
        parts.append("outside city limits")
    d = c.get("distances") or {}
    if d:
        parts.append(f"{d['supermarket_mi']:.1f} mi to a supermarket, {d['hospital_mi']:.1f} to a hospital, {d['ramp_mi']:.1f} to a freeway ramp")
    if c.get("flood_zone"):
        parts.append(f"FEMA flood zone {c['flood_zone'].replace(' (unshaded)', '')}")
    premium = c.get("zip_rent_premium_pct")
    if premium is not None and abs(premium) >= 3:
        parts.append(f"{c.get('zip', 'ZIP')} rents run {premium:+.0f}% versus the market average for the same house")
    return "; ".join(parts)
