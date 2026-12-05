import math
import statistics

from src.location import miles_between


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
    """Regression of log(rent) on log(sqft), bedrooms, build year, ZIP and (optionally) the home's value estimate, fit on rental comps.

    Options, each validated by 10-fold cross-validation on ~780 DFW comps (tools/eval_rent_features.py):
      use_value: add log(Realtor's value estimate), a quality/location proxy the other features miss (typical error 10.2% -> 9.1%).
      robust: fit by least absolute deviations (iteratively reweighted), which suits an error measured in percent and resists odd listings (-0.4 points).
      band_scale: held-out errors run about 1.08x the in-sample ones, so the percentile band is widened by that factor (it then covers 50% of held-out rents).
    The band is the median absolute residual, not a normal-theory sigma, because rent errors have heavy tails.
    ZIPs absent from the comps just get the average (zero) ZIP effect.
    """

    Z = 0.674  # standard normal quartile, for the 25th/75th percentile band

    def __init__(self, comps, ridge=1.0, spatial=None, use_value=False, robust=False, band_scale=1.0):
        # Most old-city apartment listings give no build year; they take the comps' median year rather than being dropped
        # (Pittsburgh: 137 of 195 comps). Dallas comps are searched with a year filter, so all of them carry one.
        years = [c["year_built"] for c in comps if c.get("year_built")]
        comps = [c if c.get("year_built") else {**c, "year_built": statistics.median(years)} for c in comps if c.get("zip") and (c.get("year_built") or years)]
        self.zips = sorted({c["zip"] for c in comps})
        values = [c["realtor_estimate"] for c in comps if c.get("realtor_estimate")]
        self.use_value = bool(use_value and values)
        self.value_median = statistics.median(values) if values else None
        x = [self._features(c["beds"], c["sqft"], c["year_built"], c["zip"], c.get("realtor_estimate")) for c in comps]
        y = [math.log(c["price"]) for c in comps]
        k = len(x[0])
        weights = [1.0] * len(y)
        for _ in range(8 if robust else 1):
            xtx = [[sum(w * row[i] * row[j] for w, row in zip(weights, x)) + (ridge if i == j and i > 0 else 0) for j in range(k)] for i in range(k)]
            xty = [sum(w * row[i] * yy for w, row, yy in zip(weights, x, y)) for i in range(k)]
            self.weights = solve(xtx, xty)
            residuals = [yy - sum(w * f for w, f in zip(self.weights, row)) for row, yy in zip(x, y)]
            if robust:
                weights = [1.0 / max(abs(r), 0.02) for r in residuals]
        mad = statistics.median(abs(r) for r in residuals)
        self.sigma = 1.4826 * mad * band_scale
        self.n = len(comps)
        self.zip_counts = {z: sum(1 for c in comps if c["zip"] == z) for z in self.zips}
        # Pockets: the base model's leftover error is spatially correlated, so a home's rent is nudged by nearby rentals' leftovers.
        self.spatial = spatial
        self.local = [(c["lat"], c["lon"], c.get("address"), r) for c, r in zip(comps, residuals) if c.get("lat") and c.get("lon")] if spatial else []

    def zip_premium_pct(self, zip_code, min_comps=10):
        """Rent for the same house in this ZIP versus the comp-weighted corridor average, in percent; None if the ZIP has few comps."""
        if self.zip_counts.get(zip_code, 0) < min_comps:
            return None
        effects = {z: self.weights[4 + i] for i, z in enumerate(self.zips)}
        mean = sum(self.zip_counts[z] * e for z, e in effects.items()) / sum(self.zip_counts.values())
        return (math.exp(effects[zip_code] - mean) - 1) * 100

    def _features(self, beds, sqft, year_built, zip_code, value=None):
        row = [1.0, math.log(sqft), beds, (year_built - 2015) / 10] + [1.0 if zip_code == z else 0.0 for z in self.zips]
        if self.use_value:
            row.append(math.log(value if value else self.value_median))
        return row

    def predict(self, beds, sqft, year_built, zip_code, value=None):
        """Returns (median, p25, p75) monthly rent."""
        mid = sum(w * f for w, f in zip(self.weights, self._features(beds, sqft, year_built, zip_code, value)))
        return math.exp(mid), math.exp(mid - self.Z * self.sigma), math.exp(mid + self.Z * self.sigma)

    def value_effect_pct(self, listing):
        """How much the value estimate moved this home's rent versus a home valued at the comps' median, in percent (0 if not used)."""
        value = listing.get("realtor_estimate")
        if not self.use_value or not value:
            return 0.0
        unit_value = value / 2 if listing["property_type"] == "multi_family" else value
        return (math.exp(self.weights[-1] * (math.log(unit_value) - math.log(self.value_median))) - 1) * 100

    def local_adjustment(self, lat, lon, address=None):
        """Gaussian-weighted mean of nearby rentals' leftover log-error, shrunk toward zero when few are near. Returns (adjustment, weight)."""
        if not self.local or lat is None or lon is None:
            return 0.0, 0.0
        h, shrink = self.spatial["bandwidth_miles"], self.spatial["shrink"]
        num = den = 0.0
        for c_lat, c_lon, c_address, residual in self.local:
            if address is not None and c_address == address:
                continue
            d = miles_between(lat, lon, c_lat, c_lon)
            if d < 3 * h:
                w = math.exp(-d * d / (2 * h * h))
                num += w * residual
                den += w
        return num / (den + shrink), den

    def predict_listing(self, listing):
        """Rent for a screened listing. A building of n units (`units`, default 2 for a duplex) is priced as n equal units."""
        year = min(listing["year_built"], 2026)
        value = listing.get("realtor_estimate")
        factor = math.exp(self.local_adjustment(listing.get("lat"), listing.get("lon"), listing.get("address"))[0])
        if listing["property_type"] == "multi_family":
            n = listing.get("units") or 2
            unit_beds = max(round((listing["beds"] or n) / n), 1)
            return tuple(n * v * factor for v in self.predict(unit_beds, listing["sqft"] / n, year, listing["zip"], value / n if value else None))
        return tuple(v * factor for v in self.predict(listing["beds"], listing["sqft"], year, listing["zip"], value))
