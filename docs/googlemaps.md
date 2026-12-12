# googlemaps module

!!! note "API key security in notebooks and exports"
    `GoogleMapsMap.to_html()` redacts `api_key` and sensitive query parameters in layer URLs by default (`include_api_key=False`). Because `api_key` is a synced widget trait for browser initialization, saved `.ipynb` files that persist widget state metadata can still store the key. Restrict your `GOOGLE_MAPS_API_KEY` by HTTP referrer in Google Cloud Console and clear notebook outputs/widget state before committing notebooks. Note that static `to_image()` / `to_pdf()` capture opens a temporary `file://` page in headless Chromium, which does not send an HTTP `Referer` header, so website-restricted keys will not render during `file://` static capture.

::: anymap_ts.googlemaps
