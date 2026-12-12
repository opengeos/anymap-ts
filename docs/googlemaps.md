# googlemaps module

!!! note "API key security in notebooks and HTML exports"
    `GoogleMapsMap.to_html()` redacts `api_key` by default (`include_api_key=False`). Because `api_key` is a synced widget trait for browser initialization, saved `.ipynb` files that persist widget state metadata can still store the key. Restrict your `GOOGLE_MAPS_API_KEY` by HTTP referrer in Google Cloud Console and clear notebook outputs/widget state before committing notebooks.

::: anymap_ts.googlemaps
