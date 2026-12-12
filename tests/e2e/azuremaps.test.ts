/**
 * End-to-end Playwright verification of the AzureMapsMap backend.
 *
 * - Always verifies standalone HTML bundle loading, subscription key redaction,
 *   and the inline setup notice when AZURE_MAPS_KEY is absent.
 * - When AZURE_MAPS_KEY is set in the environment, also runs a live
 *   real-Azure-Maps Chromium render test (style, GeoJSON, marker, traffic,
 *   controls, layer control, and legend).
 */
import { test, expect } from '@playwright/test';
import { execFileSync } from 'child_process';
import { existsSync, mkdtempSync, readFileSync, rmSync } from 'fs';
import { tmpdir } from 'os';
import { join, resolve } from 'path';

const REPO_ROOT = resolve(__dirname, '../..');
const VENV_PYTHON = join(REPO_ROOT, '.venv', 'bin', 'python');
const PYTHON_BIN =
  process.env.ANYMAP_TEST_PYTHON || (existsSync(VENV_PYTHON) ? VENV_PYTHON : 'python3');
const HAS_AZURE_KEY = Boolean((process.env.AZURE_MAPS_KEY || '').trim());

test.describe('AzureMapsMap standalone HTML', () => {
  let tmpDir: string;
  let redactedHtmlPath: string;
  let liveHtmlPath: string;

  test.beforeAll(() => {
    tmpDir = mkdtempSync(join(tmpdir(), 'anymap-azuremaps-e2e-'));
    redactedHtmlPath = join(tmpDir, 'azuremaps_redacted.html');
    liveHtmlPath = join(tmpDir, 'azuremaps_live.html');

    const script = `
import os
from anymap_ts import AzureMapsMap

fc = {
    "type": "FeatureCollection",
    "features": [
        {
            "type": "Feature",
            "properties": {"name": "Space Needle"},
            "geometry": {"type": "Point", "coordinates": [-122.3493, 47.6205]},
        },
        {
            "type": "Feature",
            "properties": {"name": "Downtown Core"},
            "geometry": {
                "type": "Polygon",
                "coordinates": [[[-122.35, 47.60], [-122.32, 47.60], [-122.32, 47.625], [-122.35, 47.625], [-122.35, 47.60]]],
            },
        },
    ],
}

m_safe = AzureMapsMap(
    center=[-122.3321, 47.6062],
    zoom=11,
    style="road",
    subscription_key="REDACTED_AZURE_TEST_KEY",
    height="600px",
)
m_safe.add_geojson(fc, name="Seattle Features")
m_safe.to_html(${JSON.stringify(redactedHtmlPath)}, title="AzureMaps Redacted")

live_key = os.environ.get("AZURE_MAPS_KEY", "").strip()
if live_key:
    m_live = AzureMapsMap(
        center=[-122.3321, 47.6062],
        zoom=11.5,
        pitch=30,
        style="road",
        subscription_key=live_key,
        height="600px",
    )
    m_live.add_geojson(fc, name="Seattle Features")
    m_live.add_marker(-122.3321, 47.6062, title="Seattle", popup="Azure Maps Web SDK v3")
    m_live.set_traffic(incidents=True, flow="relative")
    m_live.add_control("zoom", position="top-left")
    m_live.add_control("compass", position="top-left")
    m_live.add_layer_control(position="top-right")
    m_live.add_legend(title="Legend", legend_dict={"Zone": "#38bdf8", "Landmark": "#ef4444"})
    m_live.to_html(${JSON.stringify(liveHtmlPath)}, title="AzureMaps Live E2E", include_api_key=True)
`;
    execFileSync(PYTHON_BIN, ['-c', script], { cwd: REPO_ROOT, stdio: 'inherit' });
  });

  test.afterAll(() => {
    if (tmpDir) {
      rmSync(tmpDir, { recursive: true, force: true });
    }
  });

  test('redacted HTML export omits subscription_key and renders clean setup notice in Chromium', async ({
    page,
  }) => {
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push(err.message));

    const htmlText = readFileSync(redactedHtmlPath, 'utf-8');
    expect(htmlText).not.toContain('REDACTED_AZURE_TEST_KEY');

    await page.goto(`file://${redactedHtmlPath}`);
    await expect(page.locator('.anymap-azuremaps-notice')).toBeVisible({ timeout: 10000 });
    await expect(page.locator('.anymap-azuremaps-notice')).toContainText('AZURE_MAPS_KEY');
    expect(errors).toEqual([]);
  });

  test('live Azure Maps renders canvas, controls, and legend when AZURE_MAPS_KEY is set', async ({
    page,
  }) => {
    test.skip(!HAS_AZURE_KEY, 'AZURE_MAPS_KEY not set in environment');
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push(err.message));

    await page.goto(`file://${liveHtmlPath}`);
    const canvas = page.locator('.anymap-azuremaps-canvas canvas').first();
    await expect(canvas).toBeVisible({ timeout: 25000 });
    const box = await canvas.boundingBox();
    expect(box && box.width > 200 && box.height > 200).toBeTruthy();
    await expect(page.locator('.anymap-azuremaps-panel').first()).toBeVisible();
    expect(errors).toEqual([]);
  });
});
