# Contributing

Contributions are welcome, and they are greatly appreciated! Every little bit helps, and credit will always be given.

## Types of Contributions

### Report Bugs

Report bugs at <https://github.com/opengeos/anymap-ts/issues>.

If you are reporting a bug, please include:

- Your operating system name and version.
- Any details about your local setup that might be helpful in troubleshooting.
- Detailed steps to reproduce the bug.

### Fix Bugs

Look through the GitHub issues for bugs. Anything tagged with "bug" and "help wanted" is open to whoever wants to implement it.

### Implement Features

Look through the GitHub issues for features. Anything tagged with "enhancement" and "help wanted" is open to whoever wants to implement it.

### Write Documentation

anymap-ts could always use more documentation, whether as part of the official docs, in docstrings, or even on the web in blog posts, articles, and such.

### Submit Feedback

The best way to send feedback is to file an issue at <https://github.com/opengeos/anymap-ts/issues>.

If you are proposing a feature:

- Explain in detail how it would work.
- Keep the scope as narrow as possible, to make it easier to implement.
- Remember that this is a volunteer-driven project, and that contributions are welcome.

## Get Started!

Ready to contribute? Here's how to set up anymap-ts for local development.

1. Fork the anymap-ts repo on GitHub.

2. Clone your fork locally:

    ```bash
    git clone git@github.com:your_name_here/anymap-ts.git
    ```

3. Install your local copy into a virtual environment:

    ```bash
    cd anymap-ts
    pip install -e ".[dev]"
    npm install --legacy-peer-deps
    ```

4. Create a branch for local development:

    ```bash
    git checkout -b name-of-your-bugfix-or-feature
    ```

5. Make your changes locally.

6. Build the TypeScript bundles and run checks:

    ```bash
    npm run typecheck
    npx eslint src/ --quiet
    npm test
    npm run build:lib
    node scripts/check_bundle_size.mjs
    python scripts/check_release_sync.py
    ruff check anymap_ts tests
    mypy anymap_ts
    pytest
    ```

7. Commit your changes and push your branch to GitHub:

    ```bash
    git add .
    git commit -m "Your detailed description of your changes."
    git push origin name-of-your-bugfix-or-feature
    ```

8. Submit a pull request through the GitHub website.

## Pull Request Guidelines

Before you submit a pull request, check that it meets these guidelines:

1. The pull request should include tests if applicable.
2. If the pull request adds functionality, the docs should be updated.
3. The pull request should work for Python 3.10+.

## Project Structure

```
anymap-ts/
├── src/                    # TypeScript source (16 backend renderers)
│   ├── core/               # Base classes & binary GeoArrow helpers
│   ├── maplibre/           # MapLibre implementation
│   ├── mapbox/             # Mapbox implementation
│   ├── leaflet/            # Leaflet implementation
│   ├── openlayers/         # OpenLayers implementation
│   ├── deckgl/             # Standalone DeckGL implementation
│   ├── cesium/             # Cesium implementation
│   ├── keplergl/           # KeplerGL implementation
│   ├── potree/             # Potree implementation
│   ├── geolibre/           # GeoLibre iframe bridge
│   ├── googlemaps/         # Google Maps implementation
│   ├── rustgis/            # RustGIS iframe bridge
│   ├── arcgis/             # ArcGIS Maps SDK implementation
│   ├── d3geo/              # D3-Geo pure-SVG implementation
│   ├── globegl/            # Globe.gl 3D globe implementation
│   ├── azuremaps/          # Azure Maps implementation
│   ├── echarts/            # Apache ECharts implementation
│   └── types/              # Type definitions
├── anymap_ts/              # Python package (16 widget backends)
│   ├── maplibre.py         # MapLibreMap class
│   ├── mapbox.py           # MapboxMap class
│   ├── leaflet.py          # LeafletMap class
│   ├── openlayers.py       # OpenLayersMap class
│   ├── deckgl.py           # DeckGLMap class
│   ├── cesium.py           # CesiumMap class
│   ├── keplergl.py         # KeplerGLMap class
│   ├── potree.py           # PotreeViewer class
│   ├── geolibre.py         # GeoLibreMap class
│   ├── googlemaps.py       # GoogleMapsMap class
│   ├── rustgis.py          # RustGISMap class
│   ├── arcgis.py           # ArcGISMap class
│   ├── d3geo.py            # D3GeoMap class
│   ├── globegl.py          # GlobeGLMap class
│   ├── azuremaps.py        # AzureMapsMap class
│   ├── echarts.py          # EChartsMap class
│   └── static/             # Built JS/CSS bundles
├── scripts/                # Unified esbuild runner, bundle budgets & release sync
└── docs/                   # Zensical docs & per-backend notebooks (docs/<backend>/)
```

## Build Commands

```bash
# Build all 16 library bundles + code-split CDN entries (via scripts/build.mjs)
npm run build:lib

# Build all libraries plus Vite examples
npm run build:all

# Build specific libraries
npm run build:maplibre
npm run build:mapbox
npm run build:leaflet
npm run build:deckgl
npm run build:openlayers
npm run build:cesium
npm run build:keplergl
npm run build:potree
npm run build:geolibre
npm run build:googlemaps
npm run build:rustgis
npm run build:arcgis
npm run build:d3geo
npm run build:globegl
npm run build:azuremaps
npm run build:echarts

# Watch mode
npm run watch
```
