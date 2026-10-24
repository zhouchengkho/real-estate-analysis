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
    """Distances in miles from a home to things people care about, from cached OpenStreetMap data (tools/fetch_poi.py)."""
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


def school_profile(detail):
    """Nearest rated public elementary, middle and high school from a Realtor /details/byid record.

    Returns {"elementary": rating|None, "middle": ..., "high": ..., "score": weighted 0-10 or None, "district": nearest schools' modal district}.
    The nearest school is a proxy for the attendance zone, which the data does not give.
    """
    public = [s for s in detail.get("schools") or [] if s.get("funding_type") == "public" and s.get("rating") is not None]
    weights = {"elementary": 0.4, "middle": 0.3, "high": 0.3}
    picks = {}
    for level in weights:
        candidates = [s for s in public if level in (s.get("education_levels") or [])]
        picks[level] = min(candidates, key=lambda s: s["distance_in_miles"]) if candidates else None
    rated = [(weights[level], pick["rating"]) for level, pick in picks.items() if pick]
    districts = [pick["district"] for pick in picks.values() if pick and pick.get("district")]
    return {
        **{level: pick["rating"] if pick else None for level, pick in picks.items()},
        "score": sum(w * r for w, r in rated) / sum(w for w, _ in rated) if rated else None,
        "district": statistics.mode(districts) if districts else None,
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


def extract_location_facts(detail_json):
    """School profile and flood facts from a Realtor /details/byid response."""
    detail = detail_json.get("detail", detail_json)
    flood = (detail.get("local") or {}).get("flood") or {}
    return {"schools": school_profile(detail), "flood_zone": ", ".join(flood.get("fema_zone") or []) or None,
            "flood_factor": flood.get("flood_factor_score")}


def _district_name(name):
    short = name.replace(" Independent School District", " ISD")
    return "McKinney" + short[len("Mckinney"):] if short.startswith("Mckinney") else short


def location_blurb(c):
    """One short sentence of location facts for a card. Informational only: location already shows up in the rent estimate."""
    parts = []
    schools = c.get("schools") or {}
    if schools.get("district"):
        ratings = "/".join("-" if schools.get(level) is None else str(schools[level]) for level in ("elementary", "middle", "high"))
        parts.append(f"{_district_name(schools['district'])}, nearest rated schools {ratings}")
    d = c.get("distances") or {}
    if d:
        parts.append(f"{d['supermarket_mi']:.1f} mi to a supermarket, {d['hospital_mi']:.1f} to a hospital, {d['ramp_mi']:.1f} to a freeway ramp")
    if c.get("flood_zone"):
        parts.append(f"FEMA flood zone {c['flood_zone'].replace(' (unshaded)', '')}")
    premium = c.get("zip_rent_premium_pct")
    if premium is not None and abs(premium) >= 3:
        parts.append(f"{c.get('zip', 'ZIP')} rents run {premium:+.0f}% versus the corridor for the same house")
    return "; ".join(parts)
