/**
 * End-to-end Playwright verification of the GlobeGLMap Three.js 3D globe backend.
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

test.describe('GlobeGLMap Backend E2E', () => {
  test.beforeAll(() => {
    tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'anymap-globegl-e2e-'));
    const pyScript = `
import pathlib
from anymap_ts import GlobeGLMap

out = pathlib.Path(${JSON.stringify(tmpDir)})
m = GlobeGLMap(center=[-40, 28], altitude=2.2, globe_texture="none", show_graticules=True, height="640px")
m.add_arcs([
    {"startLat": 40.71, "startLng": -74.01, "endLat": 51.51, "endLng": -0.13, "label": "NYC -> London"},
    {"startLat": 37.77, "startLng": -122.42, "endLat": 35.68, "endLng": 139.65, "label": "SF -> Tokyo"},
], name="flights")
m.add_rings([{"lat": 40.71, "lng": -74.01, "color": "#38bdf8"}], name="hubs")
m.add_layer_control()
m.add_legend("Routes", labels=["Transatlantic"], colors=["#38bdf8"])
m.to_html(out / "globegl_e2e.html", title="GlobeGL E2E")
`;
    execFileSync(PYTHON_BIN, ['-c', pyScript], { cwd: REPO_ROOT, stdio: 'inherit', timeout: 60000 });
  });

  test.afterAll(() => {
    if (tmpDir) {
      fs.rmSync(tmpDir, { recursive: true, force: true });
    }
  });

  test('mounts Three.js WebGL globe canvas, controls, and legend cleanly in Chromium', async ({
    page,
  }) => {
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push(err.message));

    await page.goto(`file://${path.join(tmpDir, 'globegl_e2e.html')}`, { waitUntil: 'load' });
    await expect(page.locator('.anymap-globegl-container canvas').first()).toBeVisible({ timeout: 15000 });
    await expect(page.locator('.anymap-globegl-layer-control')).toBeVisible();
    await expect(page.locator('.anymap-globegl-legend')).toBeVisible();
    await expect(page.locator('.anymap-globegl-error')).toHaveCount(0);

    const shot = await page.screenshot();
    expect(shot.byteLength).toBeGreaterThan(5000);
    expect(errors).toEqual([]);
  });
});
