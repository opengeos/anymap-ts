/**
 * End-to-end browser verification of built anymap-ts bundles across backends,
 * GeoArrow binary rendering, Leaflet parity controls, Cesium 3D UI, OpenLayers
 * XSS safety, unified timeline playback, GridMap layouts, and cartographic HTML.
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

const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'anymap-e2e-'));

test.describe('anymap-ts End-to-End Real Browser Verification (#206)', () => {
  test.beforeAll(() => {
    const pyScript = `
import pathlib
from anymap_ts import (
    MapLibreMap, DeckGLMap, LeafletMap, OpenLayersMap, CesiumMap, GridMap, StoryMap, PrintLayout
)
from anymap_ts.export import build_cartographic_html

out = pathlib.Path(${JSON.stringify(tmpDir)})

cities_list = [
    {"name": "San Francisco", "lng": -122.4194, "lat": 37.7749, "pop": 870000, "year": 2020},
    {"name": "New York", "lng": -74.0060, "lat": 40.7128, "pop": 8300000, "year": 2021},
    {"name": "Chicago", "lng": -87.6298, "lat": 41.8781, "pop": 2700000, "year": 2022},
    {"name": "Austin", "lng": -97.7431, "lat": 30.2672, "pop": 960000, "year": 2023},
    {"name": "Seattle", "lng": -122.3321, "lat": 47.6062, "pop": 740000, "year": 2024},
    {"name": "Denver", "lng": -104.9903, "lat": 39.7392, "pop": 715000, "year": 2024},
    {"name": "Miami", "lng": -80.1918, "lat": 25.7617, "pop": 442000, "year": 2025},
    {"name": "Boston", "lng": -71.0589, "lat": 42.3601, "pop": 675000, "year": 2026},
]

cities_fc = {
    "type": "FeatureCollection",
    "features": [
        {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [c["lng"], c["lat"]]},
            "properties": {k: v for k, v in c.items() if k not in ("lng", "lat")},
        }
        for c in cities_list
    ],
}

# MapLibre: GeoArrow binary points + unified timeline + project spec round-trip
ml = MapLibreMap(center=[-98.5, 39.8], zoom=3.5, controls={})
ml.add_geoarrow(cities_list, name="us-cities-arrow", color="#ef4444", radius=8.0, fit_bounds=False)
ml.add_time_control(steps=[2020, 2022, 2024, 2026], target_layer="us-cities-arrow", time_property="year")
ml.to_html(out / "maplibre.html", title="MapLibre E2E")
ml.save(out / "maplibre_project.json")

# DeckGL: binary GeoArrow ScatterplotLayer + legend + unified timeline
dg = DeckGLMap(center=[-98.5, 39.8], zoom=3.5, controls={})
dg.add_geoarrow(cities_list, name="deck-arrow", color=[255, 100, 30, 230], radius=10.0, fit_bounds=False)
dg.add_legend(title="Cities", labels=["Major City"], colors=["#ff641e"])
dg.add_time_control(steps=[0, 100, 200], target_layer="trips-1", mode="trips")
dg.to_html(out / "deckgl.html", title="DeckGL E2E")

# Leaflet: Clustering + Draw + Measure + Fullscreen + Locate + Minimap + XSS payload test
lf = LeafletMap(center=[-98.5, 39.8], zoom=4)
lf.add_cluster_layer(cities_fc, name="city-clusters", cluster_radius=80, fit_bounds=False)
lf.add_draw_control()
lf.add_measure_control()
lf.add_fullscreen_control()
lf.add_locate_control()
lf.add_minimap_control()
lf.add_legend(
    title='<img/src=x/onerror="window.__xss=1">Legend',
    items=[{"label": '<script>window.__xss=2</script>Safe', "color": "#2563eb;background:url(javascript:alert(1))"}],
)
lf.to_html(out / "leaflet.html", title="Leaflet E2E")
carto_html = build_cartographic_html(
    lf.to_html(title="Cartographic E2E") or "",
    title="Leaflet Cartographic Export",
    north_arrow=True,
    scale_bar=True,
)
(out / "cartographic.html").write_text(carto_html, encoding="utf-8")

# OpenLayers: GeoJSON + XSS popup test
ol = OpenLayersMap(center=[-122.4, 37.8], zoom=10)
ol.add_geojson(cities_fc, name="ol-cities")
ol.show_popup(-122.4, 37.8, '<img/src=x/onerror="window.__xss=3">San Francisco')
ol.to_html(out / "openlayers.html", title="OpenLayers E2E")

# Cesium: xyzservices basemap + 3D entity + layer control + legend + terrain exaggeration
cs = CesiumMap(center=[-122.4, 37.8], zoom=10)
cs.add_basemap("CartoDB.Positron")
cs.add_entity("box", -122.4, 37.8, height=500, name="sf-box", label="SF Box")
cs.set_terrain_exaggeration(2.0)
cs.add_layer_control()
cs.add_legend("Height", ["Low", "High"], ["#2563eb", "#ef4444"])
cs.to_html(out / "cesium.html", title="Cesium E2E")

# GridMap: multi-backend side-by-side HTML export
grid = GridMap([lf, ml], columns=2, titles=["Leaflet Clusters", "MapLibre GeoArrow"])
grid.to_html(out / "grid.html", title="GridMap E2E")
grid.unlink()

# Pillar 5: StoryMap scrollytelling & PrintLayout cartographic composer
story = (
    StoryMap(ml, title="San Francisco Story", subtitle="E2E Scrollytelling", theme="dark")
    .add_chapter(id="ggb", title="Golden Gate", description="Chapter one.", center=[-122.4783, 37.8199], zoom=13)
    .add_chapter(id="dt", title="Downtown", description="Chapter two.", center=[-122.399, 37.792], zoom=14, alignment="right")
)
story.to_html(out / "storymap.html")

pl = PrintLayout(
    lf,
    title="Publication Print Composer E2E",
    subtitle="With Inset & Scale Bar",
    legend_items=[{"label": "Cities", "color": "#2563eb"}],
    graticule=True,
    inset_map=True,
)
pl.to_html(out / "print_layout.html")
`;
    execFileSync(PYTHON_BIN, ['-c', pyScript], {
      cwd: REPO_ROOT,
      stdio: 'inherit',
      timeout: 60000,
    });
  });

  test.afterAll(() => {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  });

  test('MapLibre renders GeoArrow binary layer and unified timeline cleanly', async ({ page }) => {
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push(err.message));

    await page.goto(`file://${path.join(tmpDir, 'maplibre.html')}`, { waitUntil: 'load' });
    await expect(page.locator('#map canvas').first()).toBeVisible({ timeout: 20000 });
    await expect(page.locator('.anymap-unified-timeline')).toBeVisible({ timeout: 15000 });
    await expect(page.locator('.anymap-timeline-label')).toHaveText('2020');

    await page.locator('.anymap-unified-timeline button').click();
    await page.waitForTimeout(700);
    const labelText = await page.locator('.anymap-timeline-label').textContent();
    expect(['2020', '2022', '2024', '2026']).toContain(labelText?.trim());
    expect(errors).toEqual([]);
  });

  test('DeckGL renders binary GeoArrow ScatterplotLayer, legend, and timeline without errors', async ({ page }) => {
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push(err.message));

    await page.goto(`file://${path.join(tmpDir, 'deckgl.html')}`, { waitUntil: 'load' });
    await expect(page.locator('#map canvas').first()).toBeVisible({ timeout: 20000 });
    await expect(page.locator('.anymap-unified-timeline')).toBeVisible({ timeout: 15000 });
    expect(errors).toEqual([]);
  });

  test('Leaflet renders clusters, draw/measure/fullscreen/locate/minimap controls and blocks XSS', async ({ page }) => {
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push(err.message));

    await page.goto(`file://${path.join(tmpDir, 'leaflet.html')}`, { waitUntil: 'load' });
    await expect(page.locator('.leaflet-container').first()).toBeVisible({ timeout: 15000 });
    await expect(page.locator('.anymap-leaflet-draw')).toBeVisible({ timeout: 10000 });
    await expect(page.locator('.anymap-leaflet-measure')).toBeVisible({ timeout: 10000 });
    await expect(page.locator('.anymap-leaflet-fullscreen')).toBeVisible({ timeout: 10000 });
    await expect(page.locator('.anymap-leaflet-locate')).toBeVisible({ timeout: 10000 });
    await expect(page.locator('.anymap-leaflet-minimap')).toBeVisible({ timeout: 10000 });
    await expect(page.locator('.anymap-legend')).toBeVisible({ timeout: 10000 });

    const xssFlag = await page.evaluate(() => (window as unknown as { __xss?: number }).__xss);
    expect(xssFlag).toBeUndefined();
    const legendText = await page.locator('.anymap-legend').textContent();
    expect(legendText).toContain('Legend');
    expect(legendText).toContain('Safe');
    expect(errors).toEqual([]);
  });

  test('OpenLayers renders map and escapes XSS payload in popup', async ({ page }) => {
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push(err.message));

    await page.goto(`file://${path.join(tmpDir, 'openlayers.html')}`, { waitUntil: 'load' });
    await expect(page.locator('.ol-viewport')).toBeVisible({ timeout: 15000 });
    const xssFlag = await page.evaluate(() => (window as unknown as { __xss?: number }).__xss);
    expect(xssFlag).toBeUndefined();
    expect(errors).toEqual([]);
  });

  test('Cesium renders 3D globe container, layer control, and legend without page errors', async ({ page }) => {
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push(err.message));

    await page.goto(`file://${path.join(tmpDir, 'cesium.html')}`, { waitUntil: 'load' });
    await expect(page.locator('.cesium-viewer')).toBeVisible({ timeout: 20000 });
    await expect(page.locator('.anymap-cesium-layer-control')).toBeVisible({ timeout: 15000 });
    await expect(page.locator('.anymap-legend')).toBeVisible({ timeout: 15000 });
    expect(errors).toEqual([]);
  });

  test('GridMap and cartographic print overlay render cleanly', async ({ page }) => {
    await page.goto(`file://${path.join(tmpDir, 'grid.html')}`, { waitUntil: 'load' });
    await expect(page.locator('.grid-cell iframe')).toHaveCount(2);
    await expect(page.getByText('Leaflet Clusters')).toBeVisible();
    await expect(page.getByText('MapLibre GeoArrow')).toBeVisible();

    await page.goto(`file://${path.join(tmpDir, 'cartographic.html')}`, { waitUntil: 'load' });
    await expect(page.locator('.anymap-print-title')).toBeVisible();
    await expect(page.locator('.anymap-print-north')).toBeVisible();
    await expect(page.locator('.anymap-print-scale')).toBeVisible();
    const shot = await page.screenshot();
    expect(shot.byteLength).toBeGreaterThan(2000);
  });

  test('StoryMap scrollytelling navigation and PrintLayout composer render cleanly', async ({ page }) => {
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push(err.message));

    await page.goto(`file://${path.join(tmpDir, 'storymap.html')}`, { waitUntil: 'load' });
    await expect(page.locator('.story-chapter')).toHaveCount(2);
    await expect(page.locator('.story-dot')).toHaveCount(2);
    await page.locator('.story-dot[data-jump="1"]').click();
    await expect(page.locator('.story-chapter[data-chapter-index="1"]')).toHaveClass(/active/);

    await page.goto(`file://${path.join(tmpDir, 'print_layout.html')}`, { waitUntil: 'load' });
    await expect(page.locator('.print-north')).toBeVisible();
    await expect(page.locator('.print-scale')).toBeVisible();
    await expect(page.locator('.print-inset')).toBeVisible();
    await expect(page.locator('.print-legend')).toBeVisible();
    expect(errors).toEqual([]);
  });
});
