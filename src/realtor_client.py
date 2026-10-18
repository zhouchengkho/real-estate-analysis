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
