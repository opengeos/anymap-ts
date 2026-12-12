/**
 * End-to-end Playwright verification of the ArcGISMap backend.
 *
 * Uses a preloaded mock ArcGIS module registry injected via `addInitScript` so
 * CI verifies the real compiled `anymap_ts/static/arcgis.js` standalone HTML
 * bundle, API key redaction, layer creation, and clean error-free lifecycle
 * without external Esri CDN flakiness.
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

const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'anymap-arcgis-e2e-'));

test.describe('ArcGISMap Backend E2E', () => {
  test.beforeAll(() => {
    const pyScript = `
import pathlib
from anymap_ts import ArcGISMap

out = pathlib.Path(${JSON.stringify(tmpDir)})
m = ArcGISMap(center=[-122.4194, 37.7749], zoom=11, basemap="topo-vector", api_key="AAPK_E2E_REDACTED")
m.add_geojson({
    "type": "FeatureCollection",
    "features": [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [-122.4194, 37.7749]}, "properties": {"name": "SF"}}]
}, name="cities", fit_bounds=False)
m.add_marker(-122.4194, 37.7749, title="SF", popup="Hello ArcGIS")
m.add_layer_control()
m.add_legend()
m.to_html(out / "arcgis_e2e.html", title="ArcGIS E2E")
`;
    execFileSync(PYTHON_BIN, ['-c', pyScript], { cwd: REPO_ROOT, stdio: 'inherit', timeout: 60000 });
  });

  test.afterAll(() => {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  });

  test('redacts API key and initializes compiled ArcGIS bundle cleanly in Chromium', async ({ page }) => {
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push(err.message));

    const htmlPath = path.join(tmpDir, 'arcgis_e2e.html');
    const htmlText = fs.readFileSync(htmlPath, 'utf-8');
    expect(htmlText).not.toContain('AAPK_E2E_REDACTED');

    await page.addInitScript(() => {
      const sym = Symbol.for('anymap-ts.arcgis.modules');
      class L { constructor(p) { Object.assign(this, p); } add() {} remove() {} when() { return Promise.resolve(this); } }
      class M { constructor(p) { Object.assign(this, p); this.layers = []; } add(l) { this.layers.push(l); } remove() {} }
      class V {
        constructor(p) {
          this.map = p.map;
          const marker = document.createElement('div');
          marker.className = 'esri-view-surface';
          marker.textContent = 'ArcGIS View Ready';
          p.container.appendChild(marker);
          this.ui = { add() {}, remove() {} };
        }
        when() { return Promise.resolve(this); }
        goTo() { return Promise.resolve(); }
        on() { return { remove() {} }; }
        watch() { return { remove() {} }; }
        destroy() {}
      }
      globalThis[sym] = {
        esriConfig: {},
        Map: M, WebMap: M, WebScene: M, MapView: V, SceneView: V,
        GeoJSONLayer: L, FeatureLayer: L, MapImageLayer: L, TileLayer: L,
        WebTileLayer: L, WMSLayer: L, VectorTileLayer: L, GraphicsLayer: L,
        Graphic: L, Legend: L, LayerList: L, BasemapGallery: L, Search: L, Expand: L,
      };
    });

    await page.goto(`file://${htmlPath}`, { waitUntil: 'load' });
    await expect(page.locator('.esri-view-surface')).toBeVisible({ timeout: 10000 });
    await expect(page.locator('.anymap-arcgis-error')).toHaveCount(0);
    expect(errors).toEqual([]);
  });
});
