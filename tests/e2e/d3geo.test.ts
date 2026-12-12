/**
 * End-to-end Playwright verification of the 100% offline D3GeoMap SVG backend.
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

let tmpDir = '';

test.describe('D3GeoMap Backend E2E', () => {
  test.beforeAll(() => {
    tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'anymap-d3geo-e2e-'));
    const pyScript = `
import pathlib
from anymap_ts import D3GeoMap

out = pathlib.Path(${JSON.stringify(tmpDir)})
fc = {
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
m = D3GeoMap(projection="equalEarth", graticule=True, sphere=True, height="600px")
m.add_choropleth(fc, column="score", name="regions", cmap="viridis")
m.add_marker(-122.4194, 37.7749, title="San Francisco", color="#ef4444")
m.add_layer_control()
m.to_html(out / "d3geo_e2e.html", title="D3Geo E2E")
`;
    execFileSync(PYTHON_BIN, ['-c', pyScript], { cwd: REPO_ROOT, stdio: 'inherit', timeout: 60000 });
  });

  test.afterAll(() => {
    if (tmpDir) {
      fs.rmSync(tmpDir, { recursive: true, force: true });
    }
  });

  test('renders 100% offline SVG sphere, graticule, choropleth, markers, controls, and legend in Chromium', async ({
    page,
  }) => {
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push(err.message));

    await page.goto(`file://${path.join(tmpDir, 'd3geo_e2e.html')}`, { waitUntil: 'load' });
    await expect(page.locator('svg.anymap-d3geo-svg')).toBeVisible({ timeout: 10000 });
    await expect(page.locator('.anymap-d3geo-sphere')).toBeVisible();
    await expect(page.locator('.anymap-d3geo-graticule')).toBeVisible();
    await expect(page.locator('g[data-layer="regions"] path')).toHaveCount(2);
    await expect(page.locator('g[data-layer="__markers"] circle')).toHaveCount(1);
    await expect(page.locator('.anymap-d3geo-layer-control')).toBeVisible();
    await expect(page.locator('.anymap-d3geo-legend')).toBeVisible();

    const shot = await page.screenshot();
    expect(shot.byteLength).toBeGreaterThan(5000);
    expect(errors).toEqual([]);
  });
});
