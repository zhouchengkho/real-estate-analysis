import math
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


def solve(a, b):
    """Gaussian elimination with partial pivoting for a small dense system."""
    n = len(a)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(m[r][col]))
        m[col], m[piv] = m[piv], m[col]
        for r in range(col + 1, n):
            f = m[r][col] / m[col][col]
            for k in range(col, n + 1):
                m[r][k] -= f * m[col][k]
    x = [0.0] * n
    for i in range(n - 1, -1, -1):
        x[i] = (m[i][n] - sum(m[i][j] * x[j] for j in range(i + 1, n))) / m[i][i]
    return x


class RentModel:
    """Ridge regression of log(rent) on log(sqft), bedrooms, build year and ZIP, fit on rental comps.

    Leave-one-out on ~670 DFW comps: 10.1% mean abs error and ~0% bias, versus 11.2% and -2% for the
    median-of-matching-comps estimator. ZIPs absent from the comps just get the average (zero) ZIP effect.
    """

    Z = 0.674  # standard normal quartile, for the 25th/75th percentile band

    def __init__(self, comps, ridge=1.0):
        comps = [c for c in comps if c.get("year_built") and c.get("zip")]
        self.zips = sorted({c["zip"] for c in comps})
        x = [self._features(c["beds"], c["sqft"], c["year_built"], c["zip"]) for c in comps]
        y = [math.log(c["price"]) for c in comps]
        k = len(x[0])
        xtx = [[sum(row[i] * row[j] for row in x) + (ridge if i == j and i > 0 else 0) for j in range(k)] for i in range(k)]
        xty = [sum(row[i] * yy for row, yy in zip(x, y)) for i in range(k)]
        self.weights = solve(xtx, xty)
        residuals = [yy - sum(w * f for w, f in zip(self.weights, row)) for row, yy in zip(x, y)]
        self.sigma = math.sqrt(sum(r * r for r in residuals) / max(len(comps) - k, 1))
        self.n = len(comps)

    def _features(self, beds, sqft, year_built, zip_code):
        return [1.0, math.log(sqft), beds, (year_built - 2015) / 10] + [1.0 if zip_code == z else 0.0 for z in self.zips]

    def predict(self, beds, sqft, year_built, zip_code):
        """Returns (median, p25, p75) monthly rent."""
        mid = sum(w * f for w, f in zip(self.weights, self._features(beds, sqft, year_built, zip_code)))
        return math.exp(mid), math.exp(mid - self.Z * self.sigma), math.exp(mid + self.Z * self.sigma)

    def predict_listing(self, listing):
        """Rent for a screened listing. A duplex is two units: predict one half-sized unit and double it."""
        year = min(listing["year_built"], 2026)
        if listing["property_type"] == "multi_family":
            unit_beds = max(round((listing["beds"] or 2) / 2), 1)
            return tuple(2 * v for v in self.predict(unit_beds, listing["sqft"] / 2, year, listing["zip"]))
        return self.predict(listing["beds"], listing["sqft"], year, listing["zip"])
