/**
 * End-to-end Playwright verification of the GoogleMapsMap backend.
 *
 * - Always verifies standalone HTML bundle loading and key-redacted error UI.
 * - When GOOGLE_MAPS_API_KEY is set in the environment, also runs a live
 *   real-Google-Maps Chromium render test (hybrid map, GeoJSON, marker,
 *   traffic layer, layer control, and legend).
 */
import { test, expect } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';

const REPO_ROOT = path.resolve(__dirname, '..', '..');
const VENV_PYTHON = path.join(REPO_ROOT, '.venv', 'bin', 'python');
const PYTHON_BIN =
  process.env.ANYMAP_TEST_PYTHON ||
  (fs.existsSync(VENV_PYTHON) ? VENV_PYTHON : 'python3');

const HAS_GOOGLE_KEY = Boolean((process.env.GOOGLE_MAPS_API_KEY || '').trim());
const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'anymap-gmaps-e2e-'));

test.describe('GoogleMapsMap Backend E2E', () => {
  test.beforeAll(() => {
    const pyScript = `
import os, pathlib
from anymap_ts import GoogleMapsMap

out = pathlib.Path(${JSON.stringify(tmpDir)})

fc = {
    "type": "FeatureCollection",
    "features": [
        {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [-122.4194, 37.7749]},
            "properties": {"name": "San Francisco"},
        }
    ],
}

# 1. Default redacted export (no API key embedded)
m_safe = GoogleMapsMap(center=[-122.4194, 37.7749], zoom=12, api_key="REDACTED_TEST_KEY")
m_safe.add_geojson(fc, name="cities", fit_bounds=False)
m_safe.to_html(out / "googlemaps_redacted.html", title="Google Maps Redacted")

# 2. Live export (only when GOOGLE_MAPS_API_KEY is present)
live_key = os.environ.get("GOOGLE_MAPS_API_KEY", "").strip()
if live_key:
    m_live = GoogleMapsMap(
        center=[-122.4194, 37.7749],
        zoom=12,
        map_type="hybrid",
        traffic=True,
        api_key=live_key,
    )
    m_live.add_geojson(fc, name="sf-cities", fit_bounds=False)
    m_live.add_marker(-122.4194, 37.7749, popup="San Francisco, CA", title="SF")
    m_live.add_circle(-122.4194, 37.7749, radius=1500, name="sf-radius")
    m_live.add_layer_control(position="top-right")
    m_live.add_legend(title="Bay Area", labels=["City", "Radius"], colors=["#3388ff", "#3b82f6"])
    m_live.to_html(out / "googlemaps_live.html", title="Google Maps Live E2E", include_api_key=True)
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

  test('redacted HTML export omits API key and shows clean inline setup message', async ({ page }) => {
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push(err.message));

    const htmlText = fs.readFileSync(path.join(tmpDir, 'googlemaps_redacted.html'), 'utf-8');
    expect(htmlText).not.toContain('REDACTED_TEST_KEY');

    await page.goto(`file://${path.join(tmpDir, 'googlemaps_redacted.html')}`, { waitUntil: 'load' });
    await expect(page.locator('.anymap-googlemaps-error')).toBeVisible({ timeout: 10000 });
    await expect(page.locator('.anymap-googlemaps-error')).toContainText('GOOGLE_MAPS_API_KEY');
    expect(errors).toEqual([]);
  });

  test('live Google Maps renders map, controls, and legend with GOOGLE_MAPS_API_KEY', async ({ page }) => {
    test.skip(!HAS_GOOGLE_KEY, 'GOOGLE_MAPS_API_KEY not set in environment');
    const errors: string[] = [];
    const consoleErrors: string[] = [];
    page.on('pageerror', (err) => errors.push(err.message));
    page.on('console', (msg) => {
      if (msg.type() === 'error') consoleErrors.push(msg.text());
    });

    const liveHtml = fs.readFileSync(path.join(tmpDir, 'googlemaps_live.html'), 'utf-8');
    const server = http.createServer((_req, res) => {
      res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' });
      res.end(liveHtml);
    });
    const desiredPort = Number(process.env.ANYMAP_GMAPS_PORT || 0);
    await new Promise<void>((resolve) => server.listen(desiredPort, '127.0.0.1', resolve));
    const address = server.address();
    const port = typeof address === 'object' && address ? address.port : desiredPort;

    try {
      await page.goto(`http://localhost:${port}/`, { waitUntil: 'load' });
      await expect(page.locator('.anymap-googlemaps-layer-control')).toBeVisible({ timeout: 20000 });
      await expect(page.locator('.anymap-googlemaps-legend')).toBeVisible({ timeout: 10000 });
      await expect(page.locator('.anymap-googlemaps-error')).toHaveCount(0);

      // Wait briefly so Google Maps finishes async referrer/key validation.
      await page.waitForTimeout(2000);

      const refererBlocked = consoleErrors.some((msg) => msg.includes('RefererNotAllowedMapError'));
      if (refererBlocked) {
        test.skip(
          true,
          `GOOGLE_MAPS_API_KEY rejected http://localhost:${port}/ (RefererNotAllowedMapError); set ANYMAP_GMAPS_PORT to an allowlisted port`,
        );
      }

      await expect(page.locator('.gm-style')).toBeVisible({ timeout: 15000 });
      await expect(page.locator('.gm-err-container')).toHaveCount(0);

      const shot = await page.screenshot();
      expect(shot.byteLength).toBeGreaterThan(5000);
      expect(errors).toEqual([]);
    } finally {
      server.close();
    }
  });
});
