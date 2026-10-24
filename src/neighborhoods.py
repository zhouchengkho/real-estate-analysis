from src.geo import same_district
from src.location import miles_between


def group_neighborhoods(rows, radius_miles):
    """Group homes into neighborhoods. `rows` are in priority order (best first). The best remaining home leads a neighborhood made of
    every other remaining home within `radius_miles` and in the same school district (unknown location or district: its own group).

    Returns [(lead, members)] with members in priority order, lead first. Homes in one neighborhood share a builder, HOA, tax district,
    schools and market risk, so they are one opportunity, not several.
    """
    remaining = list(rows)
    groups = []
    while remaining:
        lead = remaining[0]
        members = [lead]
        if lead.get("lat") is not None and lead.get("isd"):
            members += [r for r in remaining[1:] if r.get("lat") is not None and same_district(lead.get("isd"), r.get("isd"))
                        and miles_between(lead["lat"], lead["lon"], r["lat"], r["lon"]) <= radius_miles]
        taken = {id(m) for m in members}
        groups.append((lead, members))
        remaining = [r for r in remaining if id(r) not in taken]
    return groups


def neighbor_summary(member):
    return {"property_id": member["property_id"], "address": member["address"], "price": member["price"],
            "cash_on_cash_pct": member["cash_on_cash_pct"]}
