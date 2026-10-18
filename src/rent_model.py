import statistics


def usable_comps(comps, *, min_rent=500, max_rent=8000, min_sqft=400):
    """Drop rental comps with missing or implausible rent/size/beds."""
    return [
        c for c in comps
        if c.get("price") and c.get("sqft") and c.get("beds") is not None
        and min_rent <= c["price"] <= max_rent and c["sqft"] >= min_sqft
    ]


def estimate_rent(beds, sqft, comps, *, sqft_tolerance=0.25, min_comps=4):
    """Estimate monthly rent from comps. Returns (rent, method, n_comps) or (None, 'no_estimate', 0).

    Prefers comps with the same bedroom count AND similar size; falls back to bedroom count only,
    then size only. Median, not mean, so one luxury listing can't skew the estimate.
    """
    same_beds = [c for c in comps if round(c["beds"]) == round(beds)]
    similar_size = [c for c in comps if abs(c["sqft"] - sqft) / sqft <= sqft_tolerance]
    both = [c for c in same_beds if c in similar_size]

    if len(both) >= min_comps:
        return statistics.median(c["price"] for c in both), "beds+sqft", len(both)
    if len(same_beds) >= min_comps:
        # Same bedroom count but different size: scale rent by relative size (damped, since rent isn't linear in sqft).
        scale = (sqft / statistics.median(c["sqft"] for c in same_beds)) ** 0.7
        return statistics.median(c["price"] for c in same_beds) * min(max(scale, 0.6), 1.3), "beds(size-adjusted)", len(same_beds)
    if len(similar_size) >= min_comps:
        return statistics.median(c["price"] for c in similar_size), "sqft", len(similar_size)
    return None, "no_estimate", 0


def estimate_listing_rent(listing, comps, **kwargs):
    """Rent for a screened listing. A duplex is two units: estimate one half-sized unit and double it."""
    if listing["property_type"] == "multi_family":
        unit_beds = max(round((listing["beds"] or 2) / 2), 1)
        rent, method, n = estimate_rent(unit_beds, listing["sqft"] / 2, comps, **kwargs)
        return (rent * 2 if rent is not None else None), f"duplex:{method}", n
    return estimate_rent(listing["beds"], listing["sqft"], comps, **kwargs)
