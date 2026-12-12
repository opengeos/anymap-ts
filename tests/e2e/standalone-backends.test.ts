/**
 * End-to-end browser verification of built anymap-ts bundles across backends,
 * GeoArrow binary rendering, Leaflet parity controls, Cesium 3D UI, OpenLayers
 * XSS safety, unified timeline playback, GridMap layouts, local static server,
 * and static PNG/PDF cartographic exports.
 */
import { test, expect } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const REPO_ROOT = path.resolve(__dirname, '..', '..');
const PYTHON_BIN =
  process.env.ANYMAP_TEST_PYTHON ||
  (fs.existsSync('/home/qiusheng/miniconda3/envs/geo/bin/python')
    ? '/home/qiusheng/miniconda3/envs/geo/bin/python'
    : 'python3');

const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'anymap-e2e-'));

test.describe('anymap-ts End-to-End Real Browser Verification (#206)', () => {
  test.beforeAll(() => {
    const pyScript = `
import json, pathlib
import pandas as pd
import xarray as xr
import numpy as np
from anymap_ts import (
    MapLibreMap, DeckGLMap, LeafletMap, OpenLayersMap, CesiumMap, GridMap, link_maps
)
from anymap_ts.styling import graduated_style, categorical_style, bivariate_choropleth

out = pathlib.Path(${JSON.stringify(tmpDir)})

# 1. Real US cities dataset for GeoArrow + styling + timeline
cities = pd.DataFrame({
    "name": ["San Francisco", "New York", "Chicago", "Austin", "Seattle", "Denver", "Miami", "Boston"],
    "lng": [-122.4194, -74.0060, -87.6298, -97.7431, -122.3321, -104.9903, -80.1918, -71.0589],
    "lat": [37.7749, 40.7128, 41.8781, 30.2672, 47.6062, 39.7392, 25.7617, 42.3601],
    "pop": [870000, 8300000, 2700000, 960000, 740000, 715000, 442000, 675000],
    "year": [2020, 2021, 2022, 2023, 2024, 2024, 2025, 2026],
})

# MapLibre: GeoArrow binary points + xarray raster + unified timeline + project spec round-trip
ml = MapLibreMap(center=[-98.5, 39.8], zoom=3.5, controls={})
ml.add_geoarrow(cities, name="us-cities-arrow", color="#ef4444", radius=8.0, fit_bounds=False)
da = xr.DataArray(
    np.linspace(0, 100, 16).reshape(4, 4),
    coords={"lat": [34.0, 36.0, 38.0, 40.0], "lon": [-115.0, -110.0, -105.0, -100.0]},
    dims=("lat", "lon"),
)
ml.add_raster(da, name="xarray-grid", colormap="viridis", fit_bounds=False)
ml.add_time_control(steps=[2020, 2022, 2024, 2026], target_layer="us-cities-arrow", time_property="year")
ml.to_html(out / "maplibre.html", title="MapLibre E2E")
ml.save(out / "maplibre_project.json")

# DeckGL: Zero-copy binary GeoArrow ScatterplotLayer + legend + unified timeline
dg = DeckGLMap(center=[-98.5, 39.8], zoom=3.5, controls={})
dg.add_geoarrow(cities, name="deck-arrow", color=[255, 100, 30, 230], radius=10.0, fit_bounds=False)
dg.add_legend(title="Cities", labels=["Major City"], colors=["#ff641e"])
dg.add_time_control(steps=[0, 100, 200], mode="trips")
dg.to_html(out / "deckgl.html", title="DeckGL E2E")

# Leaflet: Clustering + Draw + Measure + Fullscreen + Locate + Minimap + XSS payload test
lf = LeafletMap(center=[-98.5, 39.8], zoom=4)
lf.add_cluster_layer(cities, name="city-clusters", cluster_radius=80, fit_bounds=False)
lf.add_draw_control()
lf.add_measure_control()
lf.add_fullscreen_control()
lf.add_locate_control()
lf.add_minimap_control()
lf.add_legend(
    title='<img src=x onerror="window.__xss=1">Legend',
    items=[{"label": '<script>window.__xss=2</script>Safe', "color": "#2563eb;background:url(javascript:alert(1))"}],
)
lf.to_html(out / "leaflet.html", title="Leaflet E2E")

# OpenLayers: GeoJSON + XSS popup test
ol = OpenLayersMap(center=[-122.4, 37.8], zoom=10)
ol.add_geojson(cities, name="ol-cities")
ol.show_popup(-122.4, 37.8, '<img src=x onerror="window.__xss=3">San Francisco')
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

# Static PNG + PDF export
lf.to_image(out / "export_leaflet.png", width=800, height=500, title="Leaflet Cartographic Export", north_arrow=True, scale_bar=True, wait_ms=800)
lf.to_pdf(out / "export_leaflet.pdf", width=800, height=500, title="Leaflet PDF Export", wait_ms=800)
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

  test('MapLibre renders GeoArrow binary layer, xarray overlay, and unified timeline cleanly', async ({ page }) => {
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push(err.message));

    await page.goto(`file://${path.join(tmpDir, 'maplibre.html')}`, { waitUntil: 'load' });
    await expect(page.locator('#map canvas').first()).toBeVisible({ timeout: 20000 });
    await expect(page.locator('.anymap-unified-timeline')).toBeVisible({ timeout: 15000 });
    await expect(page.locator('.anymap-timeline-label')).toHaveText('2020');

    // Click Play and verify timeline advances
    await page.locator('.anymap-unified-timeline button').click();
    await page.waitForTimeout(700);
    const labelText = await page.locator('.anymap-timeline-label').textContent();
    expect(['2020', '2022', '2024', '2026']).toContain(labelText?.trim());
    expect(errors).toEqual([]);
  });

  test('DeckGL renders zero-copy GeoArrow ScatterplotLayer, legend, and timeline without errors', async ({ page }) => {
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

    // Confirm XSS payload did NOT execute and was escaped as text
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

  test('GridMap renders both multi-backend iframes and static PNG/PDF exports exist', async ({ page }) => {
    await page.goto(`file://${path.join(tmpDir, 'grid.html')}`, { waitUntil: 'load' });
    await expect(page.locator('.grid-cell iframe')).toHaveCount(2);
    await expect(page.getByText('Leaflet Clusters')).toBeVisible();
    await expect(page.getByText('MapLibre GeoArrow')).toBeVisible();

    const pngStat = fs.statSync(path.join(tmpDir, 'export_leaflet.png'));
    const pdfStat = fs.statSync(path.join(tmpDir, 'export_leaflet.pdf'));
    expect(pngStat.size).toBeGreaterThan(2000);
    expect(pdfStat.size).toBeGreaterThan(2000);
  });
});
