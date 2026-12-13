# cdn module

`anymap_ts.cdn` configures optional CDN-hosted ES module loading so notebook outputs and exported HTML stay lightweight without embedding multi-megabyte bundles inline.

## Quick Usage

Enable CDN mode globally, per widget, or via environment variables:

```python
from anymap_ts import Map, set_cdn

# Option 1: Per-widget CDN loading
m = Map(center=[-122.4, 37.8], zoom=10, use_cdn=True)

# Option 2: Global toggle
set_cdn(True)

# Option 3: Custom or local mirror (e.g. from `anymap-ts serve`)
set_cdn(True, base_url="http://127.0.0.1:8765")
```

Environment variables:

- `ANYMAP_USE_CDN`: Set to `1`, `true`, `yes`, or `on` to enable CDN loading by default.
- `ANYMAP_CDN_URL`: Override the base URL for `anymap-ts` static assets (defaults to jsDelivr for the installed release version).

## Code-Split CDN Entry Points

In CDN mode, heavy backends (`MapLibreMap`, `MapboxMap`, `DeckGLMap`, `OpenLayersMap`, `LeafletMap`, and `PotreeViewer`) load code-split entry chunks from `cdn/<backend>.js` with automatic fallback to the single-file `<backend>.js` bundle if the split chunk is unavailable. Single-file local bundles remain the default when `use_cdn=False`.

## API Reference

::: anymap_ts.cdn
