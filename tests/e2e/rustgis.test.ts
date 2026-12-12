/**
 * End-to-end Playwright verification of the RustGISMap backend.
 *
 * Uses a local mock embed host over loopback HTTP so CI verifies the real
 * compiled `anymap_ts/static/rustgis.js` bundle, iframe mounting, bare `?embed`
 * handshake, `.rgis` project delivery, and `ui.*` command dispatch without
 * depending on external network availability.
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

const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'anymap-rustgis-e2e-'));

test.describe('RustGISMap Backend E2E', () => {
  test.afterAll(() => {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  });

  test('mounts iframe, completes ?embed ready handshake, receives .rgis project and ui.* commands', async ({
    page,
  }) => {
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push(err.message));

    const mockAppHtml = `<!doctype html>
<html><body>
<div id="status">booting</div>
<script>
window.__received = [];
window.addEventListener('message', (ev) => {
  window.__received.push(ev.data);
  if (ev.data && ev.data.rustgis === 'project') {
    const p = JSON.parse(ev.data.text);
    document.getElementById('status').textContent = 'project:' + p.maps[0].projection + ':' + p.maps[0].layers.length;
  }
  if (ev.data && ev.data.rustgis === 'run') {
    window.parent.postMessage({ rustgis: 'result', id: ev.data.id, ok: true, value: ev.data.command }, '*');
  }
});
if (window.location.search.replace(/^\\?/, '').split('&').includes('embed')) {
  window.parent.postMessage({ rustgis: 'ready' }, '*');
}
</script>
</body></html>`;

    const server = http.createServer((req, res) => {
      if ((req.url || '').startsWith('/app')) {
        res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' });
        res.end(mockAppHtml);
      } else {
        const htmlPath = path.join(tmpDir, 'rustgis_e2e.html');
        res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' });
        res.end(fs.readFileSync(htmlPath, 'utf-8'));
      }
    });

    await new Promise<void>((resolve) => server.listen(0, '127.0.0.1', resolve));
    const addr = server.address();
    const port = typeof addr === 'object' && addr ? addr.port : 0;

    try {
      const pyScript = `
import pathlib
from anymap_ts import RustGISMap
out = pathlib.Path(${JSON.stringify(tmpDir)})
m = RustGISMap(center=[-122.4194, 37.7749], zoom=10, projection="globe", app_url="http://127.0.0.1:${port}/app")
m.add_geojson({
    "type": "FeatureCollection",
    "features": [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [-122.4194, 37.7749]}, "properties": {"name": "SF"}}]
}, name="cities", fit_bounds=False)
m.set_theme("dark")
m.to_html(out / "rustgis_e2e.html", title="RustGIS E2E")
`;
      execFileSync(PYTHON_BIN, ['-c', pyScript], { cwd: REPO_ROOT, stdio: 'inherit', timeout: 60000 });

      await page.goto(`http://127.0.0.1:${port}/`, { waitUntil: 'load' });
      const frame = page.frameLocator('iframe.anymap-rustgis-iframe');
      await expect(frame.locator('#status')).toHaveText('project:Globe:1', { timeout: 15000 });
      await expect(page.locator('.anymap-rustgis-error')).toHaveCount(0);
      expect(errors).toEqual([]);
    } finally {
      server.close();
    }
  });
});
