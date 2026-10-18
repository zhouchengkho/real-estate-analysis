import time

import requests

BASE_URL = "https://redfin.realtyapi.io"


class RealtyAPIError(Exception):
    pass


def search_listings(
    api_key,
    location_name,
    *,
    search_type="For_Sale",
    status="Active",
    max_price=None,
    min_price=None,
    min_year_built=None,
    max_year_built=None,
    home_type=None,
    sort_order="Price_per_Sqft",
    result_count=1000,
    page=1,
    timeout=20,
):
    params = {
        "locationName": location_name,
        "searchType": search_type,
        "status": status,
        "resultCount": result_count,
        "page": page,
        "sortOrder": sort_order,
    }
    if max_price is not None:
        params["maxPrice"] = max_price
    if min_price is not None:
        params["minPrice"] = min_price
    if min_year_built is not None:
        params["minYearBuilt"] = min_year_built
    if max_year_built is not None:
        params["maxYearBuilt"] = max_year_built
    if home_type:
        params["homeType"] = home_type

    return _get("/search/bylocation", api_key, params, timeout)


def _parse_credit_headers(headers):
    limit = headers.get("x-credits-limit")
    remaining = headers.get("x-credits-remaining")
    if limit is None or remaining is None:
        return None
    return {"limit": int(limit), "remaining": int(remaining)}


def _get(path, api_key, params, timeout=20, base_url=None, retries=3):
    for attempt in range(retries + 1):
        try:
            resp = requests.get(
                f"{base_url or BASE_URL}{path}",
                params=params,
                headers={"x-realtyapi-key": api_key},
                timeout=timeout,
            )
        except requests.RequestException as exc:
            raise RealtyAPIError(f"Request to RealtyAPI failed: {exc}") from exc

        # Back-to-back calls sometimes get a spurious 401 "Not enough credits" even with credits left;
        # failed calls aren't billed, so waiting and retrying is safe.
        if resp.status_code == 401 and "Not enough credits" in resp.text and attempt < retries:
            time.sleep(3 * (attempt + 1))
            continue
        break

    if resp.status_code != 200:
        raise RealtyAPIError(f"RealtyAPI returned HTTP {resp.status_code}: {resp.text[:500]}")

    return resp.json(), _parse_credit_headers(resp.headers)


def get_mortgage_calculator_info(api_key, property_id, listing_id, timeout=20):
    return _get("/mortgageCalculatorInfo", api_key, {"property_id": property_id, "listing_id": listing_id}, timeout)


def get_overview(api_key, property_id, listing_id, timeout=20):
    return _get("/overview", api_key, {"property_id": property_id, "listing_id": listing_id}, timeout)
