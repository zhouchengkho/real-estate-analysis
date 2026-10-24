from src.realtyapi_client import _get

BASE_URL = "https://realtor.realtyapi.io"


def search_listings(api_key, location, *, search_type="For_Sale", result_count=200, page=1, timeout=20, **extra):
    """Search realtor.com listings. `extra` passes straight through as API params (propertyType, priceRange, yearBuiltRange, ...).

    page=1 is omitted on purpose; None-valued extras are dropped.
    """
    params = {"location": location, "searchType": search_type, "resultCount": result_count}
    if page > 1:
        params["page"] = page
    params.update({k: v for k, v in extra.items() if v is not None})
    return _get("/search/bylocation", api_key, params, timeout, base_url=BASE_URL)


def get_details(api_key, property_id, timeout=20):
    return _get("/details/byid", api_key, {"property_id": property_id}, timeout, base_url=BASE_URL)


def search_by_coordinates(api_key, latitude, longitude, radius_miles, *, search_type="For_Rent", result_count=200, timeout=20, **extra):
    """Listings inside a circle (the API turns it into a bounding box). `extra` passes through (propertyType, daysOnMarketMax, ...)."""
    params = {"latitude": latitude, "longitude": longitude, "radius": radius_miles, "searchType": search_type, "resultCount": result_count}
    params.update({k: v for k, v in extra.items() if v is not None})
    return _get("/search/bycoordinates", api_key, params, timeout, base_url=BASE_URL)
