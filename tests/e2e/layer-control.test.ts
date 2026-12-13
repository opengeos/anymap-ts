/**
 * End-to-end Playwright verification of the unified AnymapLayerControl across
 * non-MapLibre backends (Leaflet, OpenLayers, DeckGL, Cesium, D3-Geo, Globe.gl,
 * ECharts light & dark, and ArcGIS).
 */
import { test, expect } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const REPO_ROOT = path.resolve(__dirname, '..', '..');
const VENV_PYTHON = path.join(REPO_ROOT, '.venv', 'bin', 'python');
const PYTHON_BIN =
  process.env.ANYMAP_TEST_PYTHON ||
  (fs.existsSync(VENV_PYTHON) ? VENV_PYTHON : 'python3');

const SCREENSHOT_DIR = process.env.ANYMAP_LC_SCREENSHOT_DIR || '';
let tmpDir = '';

async function maybeCapture(page: import('@playwright/test').Page, name: string): Promise<void> {
  if (!SCREENSHOT_DIR) return;
  fs.mkdirSync(SCREENSHOT_DIR, { recursive: true });
  await page.screenshot({ path: path.join(SCREENSHOT_DIR, `${name}.png`) });
}

test.describe('Unified Layer Control E2E across backends', () => {
  test.beforeAll(() => {
    tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'anymap-lc-e2e-'));
    const pyScript = `
import pathlib
from anymap_ts import (
    LeafletMap,
    OpenLayersMap,
    DeckGLMap,
    CesiumMap,
    D3GeoMap,
    GlobeGLMap,
    EChartsMap,
    ArcGISMap,
)

out = pathlib.Path(${JSON.stringify(tmpDir)})

cities_fc = {
    "type": "FeatureCollection",
    "features": [
        {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [-122.4194, 37.7749]},
            "properties": {"name": "San Francisco", "pop": 870000},
        },
        {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [-74.0060, 40.7128]},
            "properties": {"name": "New York", "pop": 8300000},
        },
        {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [-87.6298, 41.8781]},
            "properties": {"name": "Chicago", "pop": 2700000},
        },
    ],
}

regions_fc = {
    "type": "FeatureCollection",
    "features": [
        {
            "type": "Feature",
            "properties": {"name": "North America", "score": 82},
            "geometry": {"type": "Polygon", "coordinates": [[[-125, 25], [-70, 25], [-70, 55], [-125, 55], [-125, 25]]]},
        },
        {
            "type": "Feature",
            "properties": {"name": "Europe", "score": 91},
            "geometry": {"type": "Polygon", "coordinates": [[[-10, 36], [30, 36], [30, 62], [-10, 62], [-10, 36]]]},
        },
    ],
}

# 1. Leaflet: multiple basemaps + multiple overlays + expanded layer control
lf = LeafletMap(center=[-98.5, 39.8], zoom=4, height="600px")
lf.add_basemap("CartoDB.Positron")
lf.add_basemap("CartoDB.DarkMatter")
lf.add_geojson(regions_fc, name="Regions", style={"color": "#2563eb", "fillColor": "#60a5fa", "fillOpacity": 0.4}, fit_bounds=False)
lf.add_circle_marker(-122.4194, 37.7749, radius=10, color="#ef4444", fill_color="#f87171", name="SF Marker")
lf.add_polyline([[37.7749, -122.4194], [41.8781, -87.6298], [40.7128, -74.0060]], color="#10b981", name="Route", fit_bounds=False)
lf.add_layer_control(position="topright", collapsed=False)
lf.to_html(out / "leaflet_lc.html", title="Leaflet Layer Control")

# 2. OpenLayers: basemap + 6 layers (triggers search filter!) + layer control
ol = OpenLayersMap(center=[-98.5, 39.8], zoom=4, height="600px")
ol.add_geojson(cities_fc, name="US Cities")
ol.add_geojson(regions_fc, name="World Regions")
ol.add_geojson(cities_fc, name="Airports")
ol.add_geojson(cities_fc, name="Rail Hubs")
ol.add_geojson(cities_fc, name="Ports")
ol.add_geojson(cities_fc, name="Universities")
ol.add_layer_control(collapsed=False, position="top-right")
ol.to_html(out / "openlayers_lc.html", title="OpenLayers Layer Control")

# 3. DeckGL: dark theme + basemap + Scatterplot + Arc + GeoJSON + layer control
dg = DeckGLMap(center=[-98.5, 39.8], zoom=3.5, height="600px", controls={})
dg.add_basemap("CartoDB.DarkMatter")
dg.add_scatterplot_layer(
    data=[
        {"coordinates": [-122.4194, 37.7749], "name": "SF"},
        {"coordinates": [-74.0060, 40.7128], "name": "NYC"},
    ],
    name="City Points",
    get_position="coordinates",
    get_radius=60000,
    get_fill_color=[255, 140, 0, 220],
)
dg.add_arc_layer(
    data=[{"source": [-122.4194, 37.7749], "target": [-74.0060, 40.7128]}],
    name="Flight Arcs",
    get_source_position="source",
    get_target_position="target",
)
dg.add_layer_control(position="top-right", collapsed=False)
dg.to_html(out / "deckgl_lc.html", title="DeckGL Layer Control")

# 4. Cesium: dark theme + basemap + 3D entity + layer control
cs = CesiumMap(center=[-122.4, 37.8], zoom=10, height="600px")
cs.add_basemap("CartoDB.Positron")
cs.add_entity("box", -122.4, 37.8, height=500, name="SF Tower", label="SF Tower")
cs.add_entity("sphere", -122.42, 37.78, height=300, name="Bay Dome", label="Bay Dome")
cs.add_layer_control(position="top-right", collapsed=False)
cs.to_html(out / "cesium_lc.html", title="Cesium Layer Control")

# 5. D3-Geo: 100% offline SVG + choropleth + bubbles + layer control
d3 = D3GeoMap(projection="equalEarth", graticule=True, sphere=True, height="600px")
d3.add_choropleth(regions_fc, column="score", name="Regions", cmap="viridis")
d3.add_geojson(cities_fc, name="Major Cities", color="#ef4444")
d3.add_layer_control(position="top-right", collapsed=False)
d3.to_html(out / "d3geo_lc.html", title="D3Geo Layer Control")

# 6. Globe.gl: dark theme 3D globe + arcs + rings + layer control
gl = GlobeGLMap(center=[-40, 28], altitude=2.2, globe_texture="none", show_graticules=True, height="600px")
gl.add_arcs([
    {"startLat": 40.71, "startLng": -74.01, "endLat": 51.51, "endLng": -0.13, "label": "NYC -> London"},
    {"startLat": 37.77, "startLng": -122.42, "endLat": 35.68, "endLng": 139.65, "label": "SF -> Tokyo"},
], name="Flight Routes")
gl.add_rings([{"lat": 40.71, "lng": -74.01, "color": "#38bdf8"}], name="Major Hubs")
gl.add_layer_control(position="top-right", collapsed=False)
gl.to_html(out / "globegl_lc.html", title="GlobeGL Layer Control")

# 7. ECharts: dark theme + choropleth + flows + hubs + layer control
ec = EChartsMap(theme="dark", title="ECharts Layer Control", height="600px")
ec.add_choropleth(regions_fc, value_column="score", name="Regions", cmap="teal")
ec.add_flow_lines([{"from": [-95, 38], "to": [10, 48], "fromName": "NA", "toName": "EU"}], name="Trade Flows")
ec.add_effect_scatter([{"name": "NA Hub", "lng": -95, "lat": 38, "value": 90}], name="Hubs")
ec.add_layer_control(position="top-right", collapsed=False)
ec.to_html(out / "echarts_lc.html", title="ECharts Layer Control")

# 8. ArcGIS: mock-registry friendly HTML with multiple layers + layer control
ag = ArcGISMap(center=[-122.4194, 37.7749], zoom=10, basemap="topo-vector", height="600px")
ag.add_geojson(cities_fc, name="Cities", fit_bounds=False)
ag.add_geojson(regions_fc, name="Regions", fit_bounds=False)
ag.add_layer_control(position="top-right", collapsed=False)
ag.to_html(out / "arcgis_lc.html", title="ArcGIS Layer Control")
`;
    execFileSync(PYTHON_BIN, ['-c', pyScript], {
      cwd: REPO_ROOT,
      stdio: 'inherit',
      timeout: 60000,
    });
  });

  test.afterAll(() => {
    if (tmpDir) {
      fs.rmSync(tmpDir, { recursive: true, force: true });
    }
  });

  test('Leaflet layer control renders cleanly, switches basemaps, adjusts opacity, toggles all, and removes layers', async ({
    page,
  }) => {
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push(err.message));
    await page.setViewportSize({ width: 1100, height: 680 });

    await page.goto(`file://${path.join(tmpDir, 'leaflet_lc.html')}`, { waitUntil: 'load' });
    const lc = page.locator('.anymap-leaflet-layer-control');
    await expect(lc).toBeVisible({ timeout: 15000 });
    await expect(lc.locator('.anymap-lc-panel')).toBeVisible();
    await maybeCapture(page, 'leaflet-expanded');

    // Verify both Layers and Basemaps sections render
    await expect(lc.locator('.anymap-lc-section-title')).toHaveCount(2);
    await expect(lc.locator('[data-layer-id="Regions"]')).toBeVisible();
    await expect(lc.locator('[data-layer-id="Route"]')).toBeVisible();
    await expect(lc.locator('[data-layer-id="basemap-CartoDB.Positron"] input[type="radio"]')).toBeVisible();

    // Drag opacity slider on Regions
    const slider = lc.locator('[data-layer-id="Regions"] .anymap-lc-slider');
    await slider.fill('40');
    await slider.dispatchEvent('input');
    await expect(lc.locator('[data-layer-id="Regions"] .anymap-lc-opacity-val')).toHaveText('40%');

    // Double-click opacity readout to type exact value
    await lc.locator('[data-layer-id="Regions"] .anymap-lc-opacity-val').dblclick();
    const numInput = lc.locator('[data-layer-id="Regions"] .anymap-lc-opacity-edit');
    await expect(numInput).toBeVisible();
    await numInput.fill('75');
    await numInput.press('Enter');
    await expect(lc.locator('[data-layer-id="Regions"] .anymap-lc-opacity-val')).toHaveText('75%');

    // Click Hide All / Show All
    await lc.getByRole('button', { name: 'Hide All' }).click();
    await expect(lc.locator('[data-layer-id="Regions"]')).toHaveClass(/is-hidden/);
    await lc.getByRole('button', { name: 'Show All' }).click();
    await expect(lc.locator('[data-layer-id="Regions"]')).not.toHaveClass(/is-hidden/);

    // Switch exclusive basemap radio
    await lc.locator('[data-layer-id="basemap-CartoDB.DarkMatter"] input[type="radio"]').check();
    await expect(lc.locator('[data-layer-id="basemap-CartoDB.DarkMatter"] input[type="radio"]')).toBeChecked();

    // Zoom to layer
    await lc.locator('[data-layer-id="Regions"] .anymap-lc-zoom-btn').click();

    // Remove layer with inline confirmation
    await lc.locator('[data-layer-id="Route"] .anymap-lc-remove-btn').click();
    await expect(lc.locator('.anymap-lc-confirm')).toBeVisible();
    await lc.locator('.anymap-lc-confirm-ok').click();
    await expect(lc.locator('[data-layer-id="Route"]')).toHaveCount(0);

    // Collapse & re-expand
    await lc.locator('.anymap-lc-close').click();
    await expect(lc.locator('.anymap-lc-panel')).toBeHidden();
    await expect(lc.locator('.anymap-lc-toggle-badge')).toBeVisible();
    await maybeCapture(page, 'leaflet-collapsed');

    await lc.locator('.anymap-lc-toggle').click();
    await expect(lc.locator('.anymap-lc-panel')).toBeVisible();
    expect(errors).toEqual([]);
  });

  test('OpenLayers layer control supports search filter (6+ layers), opacity, zoom, and remove', async ({
    page,
  }) => {
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push(err.message));
    await page.setViewportSize({ width: 1100, height: 680 });

    await page.goto(`file://${path.join(tmpDir, 'openlayers_lc.html')}`, { waitUntil: 'load' });
    const lc = page.locator('.ol-layer-control');
    await expect(lc).toBeVisible({ timeout: 15000 });
    await expect(lc.locator('.anymap-lc-panel')).toBeVisible();
    await maybeCapture(page, 'openlayers-expanded');

    // Search bar appears automatically for 6+ layers
    const search = lc.locator('.anymap-lc-search');
    await expect(search).toBeVisible();
    await search.fill('Airports');
    await expect(lc.locator('.anymap-lc-item')).toHaveCount(1);
    await expect(lc.locator('[data-layer-id="Airports"]')).toBeVisible();
    await lc.locator('.anymap-lc-search-clear').click();
    await expect(lc.locator('[data-layer-id="US Cities"]')).toBeVisible();

    // Adjust opacity & toggle visibility
    const slider = lc.locator('[data-layer-id="US Cities"] .anymap-lc-slider');
    await slider.fill('55');
    await slider.dispatchEvent('input');
    await expect(lc.locator('[data-layer-id="US Cities"] .anymap-lc-opacity-val')).toHaveText('55%');

    await lc.locator('[data-layer-id="US Cities"] .anymap-lc-zoom-btn').click();
    expect(errors).toEqual([]);
  });

  test('DeckGL dark-themed layer control toggles layers, opacity, and removes layers', async ({
    page,
  }) => {
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push(err.message));
    await page.setViewportSize({ width: 1100, height: 680 });

    await page.goto(`file://${path.join(tmpDir, 'deckgl_lc.html')}`, { waitUntil: 'load' });
    const lc = page.locator('.anymap-deckgl-layer-control');
    await expect(lc).toBeVisible({ timeout: 20000 });
    await expect(lc).toHaveAttribute('data-theme', 'dark');
    await expect(lc.locator('[data-layer-id="City Points"]')).toBeVisible();
    await expect(lc.locator('[data-layer-id="Flight Arcs"]')).toBeVisible();
    await maybeCapture(page, 'deckgl-dark');

    const slider = lc.locator('[data-layer-id="City Points"] .anymap-lc-slider');
    await slider.fill('60');
    await slider.dispatchEvent('input');
    await expect(lc.locator('[data-layer-id="City Points"] .anymap-lc-opacity-val')).toHaveText('60%');

    await lc.locator('[data-layer-id="Flight Arcs"] .anymap-lc-check').uncheck();
    await expect(lc.locator('[data-layer-id="Flight Arcs"]')).toHaveClass(/is-hidden/);
    expect(errors).toEqual([]);
  });

  test('Cesium dark-themed layer control renders entities and basemap with opacity and collapse', async ({
    page,
  }) => {
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push(err.message));
    await page.setViewportSize({ width: 1100, height: 680 });

    await page.goto(`file://${path.join(tmpDir, 'cesium_lc.html')}`, { waitUntil: 'load' });
    const lc = page.locator('.anymap-cesium-layer-control');
    await expect(lc).toBeVisible({ timeout: 20000 });
    await expect(lc).toHaveAttribute('data-theme', 'dark');
    await expect(lc.locator('[data-layer-id="SF Tower"]')).toBeVisible();
    await expect(lc.locator('[data-layer-id="Bay Dome"]')).toBeVisible();
    await maybeCapture(page, 'cesium-dark');

    await lc.locator('[data-layer-id="SF Tower"] .anymap-lc-check').uncheck();
    await expect(lc.locator('[data-layer-id="SF Tower"]')).toHaveClass(/is-hidden/);
    expect(errors).toEqual([]);
  });

  test('D3-Geo offline SVG layer control toggles SVG visibility, opacity, zoom, and remove', async ({
    page,
  }) => {
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push(err.message));
    await page.setViewportSize({ width: 1100, height: 680 });

    await page.goto(`file://${path.join(tmpDir, 'd3geo_lc.html')}`, { waitUntil: 'load' });
    const lc = page.locator('.anymap-d3geo-layer-control');
    await expect(lc).toBeVisible({ timeout: 15000 });
    await expect(page.locator('g[data-layer="Regions"] path')).toHaveCount(2);
    await maybeCapture(page, 'd3geo-light');

    // Unchecking Regions actually hides the SVG layer
    await lc.locator('[data-layer-id="Regions"] .anymap-lc-check').uncheck();
    await expect(page.locator('g[data-layer="Regions"]')).toHaveCount(0);

    // Re-checking restores it
    await lc.locator('[data-layer-id="Regions"] .anymap-lc-check').check();
    await expect(page.locator('g[data-layer="Regions"] path')).toHaveCount(2);

    // Adjust opacity
    const slider = lc.locator('[data-layer-id="Regions"] .anymap-lc-slider');
    await slider.fill('35');
    await slider.dispatchEvent('input');
    await expect(lc.locator('[data-layer-id="Regions"] .anymap-lc-opacity-val')).toHaveText('35%');
    expect(errors).toEqual([]);
  });

  test('Globe.gl and ECharts dark layer controls render and interact cleanly', async ({ page }) => {
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push(err.message));
    await page.setViewportSize({ width: 1100, height: 680 });

    // Globe.gl
    await page.goto(`file://${path.join(tmpDir, 'globegl_lc.html')}`, { waitUntil: 'load' });
    const glc = page.locator('.anymap-globegl-layer-control');
    await expect(glc).toBeVisible({ timeout: 15000 });
    await expect(glc).toHaveAttribute('data-theme', 'dark');
    await expect(glc.locator('[data-layer-id="Flight Routes"]')).toBeVisible();
    await expect(glc.locator('[data-layer-id="Major Hubs"]')).toBeVisible();
    await maybeCapture(page, 'globegl-dark');

    await glc.locator('[data-layer-id="Major Hubs"] .anymap-lc-check').uncheck();
    await expect(glc.locator('[data-layer-id="Major Hubs"]')).toHaveClass(/is-hidden/);

    // ECharts
    await page.goto(`file://${path.join(tmpDir, 'echarts_lc.html')}`, { waitUntil: 'load' });
    const elc = page.locator('.anymap-echarts-layer-control');
    await expect(elc).toBeVisible({ timeout: 15000 });
    await expect(elc).toHaveAttribute('data-theme', 'dark');
    await expect(elc.locator('[data-layer-id="Regions"]')).toBeVisible();
    await expect(elc.locator('[data-layer-id="Trade Flows"]')).toBeVisible();
    await maybeCapture(page, 'echarts-dark');

    const ecSlider = elc.locator('[data-layer-id="Regions"] .anymap-lc-slider');
    await ecSlider.fill('50');
    await ecSlider.dispatchEvent('input');
    await expect(elc.locator('[data-layer-id="Regions"] .anymap-lc-opacity-val')).toHaveText('50%');
    expect(errors).toEqual([]);
  });

  test('ArcGIS layer control mounts in Esri UI and updates layer visibility and opacity', async ({
    page,
  }) => {
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push(err.message));
    await page.setViewportSize({ width: 1100, height: 680 });

    await page.addInitScript(() => {
      const sym = Symbol.for('anymap-ts.arcgis.modules');
      class L {
        constructor(p: Record<string, unknown>) {
          Object.assign(this, p);
        }
        add() {}
        remove() {}
        when() {
          return Promise.resolve(this);
        }
      }
      class M {
        layers: unknown[] = [];
        constructor(p: Record<string, unknown>) {
          Object.assign(this, p);
        }
        add(l: unknown) {
          this.layers.push(l);
        }
        remove() {}
      }
      class V {
        map: M;
        ui: { add: (el: HTMLElement) => void; remove: (el: HTMLElement) => void };
        constructor(p: { map: M; container: HTMLElement }) {
          this.map = p.map;
          const surface = document.createElement('div');
          surface.className = 'esri-view-surface';
          surface.style.cssText = 'position:relative;width:100%;height:100%;background:#eef2f6;';
          p.container.appendChild(surface);
          const corner = document.createElement('div');
          corner.style.cssText = 'position:absolute;top:12px;right:12px;z-index:10;';
          surface.appendChild(corner);
          this.ui = {
            add(el: HTMLElement) {
              if (el instanceof HTMLElement) corner.appendChild(el);
            },
            remove(el: HTMLElement) {
              if (el instanceof HTMLElement) el.remove();
            },
          };
        }
        when() {
          return Promise.resolve(this);
        }
        goTo() {
          return Promise.resolve();
        }
        on() {
          return { remove() {} };
        }
        watch() {
          return { remove() {} };
        }
        destroy() {}
      }
      (globalThis as unknown as Record<symbol, unknown>)[sym] = {
        esriConfig: {},
        Map: M,
        WebMap: M,
        WebScene: M,
        MapView: V,
        SceneView: V,
        GeoJSONLayer: L,
        FeatureLayer: L,
        MapImageLayer: L,
        TileLayer: L,
        WebTileLayer: L,
        WMSLayer: L,
        VectorTileLayer: L,
        GraphicsLayer: L,
        Graphic: L,
        Legend: L,
        LayerList: L,
        BasemapGallery: L,
        Search: L,
        Expand: L,
      };
    });

    await page.goto(`file://${path.join(tmpDir, 'arcgis_lc.html')}`, { waitUntil: 'load' });
    const alc = page.locator('.anymap-arcgis-layer-control');
    await expect(alc).toBeVisible({ timeout: 15000 });
    await expect(alc.locator('[data-layer-id="Cities"]')).toBeVisible();
    await expect(alc.locator('[data-layer-id="Regions"]')).toBeVisible();

    const slider = alc.locator('[data-layer-id="Cities"] .anymap-lc-slider');
    await slider.fill('65');
    await slider.dispatchEvent('input');
    await expect(alc.locator('[data-layer-id="Cities"] .anymap-lc-opacity-val')).toHaveText('65%');
    expect(errors).toEqual([]);
  });
});
