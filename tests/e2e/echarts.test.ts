import { test, expect } from '@playwright/test';
import { execFileSync } from 'child_process';
import { existsSync, mkdtempSync, rmSync } from 'fs';
import { tmpdir } from 'os';
import { join, resolve } from 'path';

const REPO_ROOT = resolve(__dirname, '../..');
const VENV_PYTHON = join(REPO_ROOT, '.venv', 'bin', 'python');
const PYTHON_BIN =
  process.env.ANYMAP_TEST_PYTHON || (existsSync(VENV_PYTHON) ? VENV_PYTHON : 'python3');

test.describe('EChartsMap standalone HTML', () => {
  let tmpDir: string;
  let geoHtmlPath: string;
  let svgHtmlPath: string;

  test.beforeAll(() => {
    tmpDir = mkdtempSync(join(tmpdir(), 'anymap-echarts-e2e-'));
    geoHtmlPath = join(tmpDir, 'echarts_geo.html');
    svgHtmlPath = join(tmpDir, 'echarts_svg.html');

    const script = `
from anymap_ts import EChartsMap

fc = {
    "type": "FeatureCollection",
    "features": [
        {
            "type": "Feature",
            "properties": {"name": "West", "val": 85},
            "geometry": {"type": "Polygon", "coordinates": [[[-120, 25], [-70, 25], [-70, 50], [-120, 50], [-120, 25]]]},
        },
        {
            "type": "Feature",
            "properties": {"name": "East", "val": 42},
            "geometry": {"type": "Polygon", "coordinates": [[[0, 35], [40, 35], [40, 58], [0, 58], [0, 35]]]},
        },
    ],
}

m = EChartsMap(theme="dark", title="ECharts E2E", height="600px")
m.add_choropleth(fc, value_column="val", name="Regions", cmap="teal")
m.add_flow_lines([{"from": [-95, 38], "to": [20, 46], "fromName": "West", "toName": "East"}], name="Flows")
m.add_effect_scatter([{"name": "West Hub", "lng": -95, "lat": 38, "value": 90}], name="Hubs")
m.add_layer_control(position="top-right")
m.to_html(${JSON.stringify(geoHtmlPath)}, title="ECharts Geo E2E")

svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 200"><rect name="Hall A" x="10" y="10" width="170" height="180"/><rect name="Hall B" x="210" y="10" width="170" height="180"/></svg>'
s = EChartsMap(theme="light", renderer="svg", title="SVG Floorplan", height="500px")
s.add_svg_map(svg, map_name="halls", values={"Hall A": 92, "Hall B": 34}, cmap="ylorrd")
s.to_html(${JSON.stringify(svgHtmlPath)}, title="ECharts SVG E2E")
`;
    execFileSync(PYTHON_BIN, ['-c', script], { cwd: REPO_ROOT, stdio: 'inherit' });
  });

  test.afterAll(() => {
    if (tmpDir) {
      rmSync(tmpDir, { recursive: true, force: true });
    }
  });

  test('renders ECharts geo canvas map and SVG floorplan cleanly in Chromium', async ({ page }) => {
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push(err.message));

    await page.goto(`file://${geoHtmlPath}`);
    const canvas = page.locator('.anymap-echarts-canvas canvas').first();
    await expect(canvas).toBeVisible({ timeout: 15000 });
    const box = await canvas.boundingBox();
    expect(box && box.width > 200 && box.height > 200).toBeTruthy();
    await expect(page.locator('.anymap-echarts-panel')).toBeVisible();
    expect(errors).toEqual([]);

    await page.goto(`file://${svgHtmlPath}`);
    const svgEl = page.locator('.anymap-echarts-canvas svg').first();
    await expect(svgEl).toBeVisible({ timeout: 15000 });
    const svgBox = await svgEl.boundingBox();
    expect(svgBox && svgBox.width > 200 && svgBox.height > 200).toBeTruthy();
    expect(errors).toEqual([]);
  });
});
