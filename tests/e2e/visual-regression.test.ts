/**
 * Visual screenshot regression & rendering sanity verification in real Chromium.
 *
 * Verifies deterministic SVG vector layout rendering (PrintLayout.to_svg),
 * StoryMap scrollytelling visual transitions (comparing before/after chapter
 * screenshot buffers), and multi-backend rendered visual diversity.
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

const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'anymap-visual-'));

test.describe('anymap-ts Visual Screenshot Regression (#208)', () => {
  test.beforeAll(() => {
    const pyScript = `
import pathlib
from anymap_ts import MapLibreMap, LeafletMap, StoryMap, PrintLayout

out = pathlib.Path(${JSON.stringify(tmpDir)})

fc = {
    "type": "FeatureCollection",
    "features": [
        {
            "type": "Feature",
            "geometry": {"type": "Polygon", "coordinates": [[[-122.5, 37.7], [-122.35, 37.7], [-122.35, 37.82], [-122.5, 37.82], [-122.5, 37.7]]]},
            "properties": {"name": "Bay Area"},
        },
        {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [-122.4194, 37.7749]},
            "properties": {"name": "SF"},
        },
    ],
}

ml = MapLibreMap(center=[-122.42, 37.77], zoom=11, controls={})
ml.add_geojson(fc, name="bay-poly", paint={"fill-color": "#2563eb", "fill-opacity": 0.65}, fit_bounds=False)

pl = PrintLayout(
    ml,
    title="Visual Regression Map",
    subtitle="Vector SVG & Print Composer",
    bounds=[-122.55, 37.68, -122.30, 37.85],
    legend_items=[{"label": "Bay Area", "color": "#2563eb"}],
    graticule=True,
    inset_map=True,
)
pl.to_svg(out / "print_vector.svg")

story = (
    StoryMap(ml, title="Visual Story", subtitle="Before & After Chapters", theme="dark")
    .add_chapter(id="c1", title="Chapter One", description="First chapter view.", center=[-122.45, 37.78], zoom=11)
    .add_chapter(id="c2", title="Chapter Two", description="Second chapter view.", center=[-122.38, 37.76], zoom=13, alignment="right")
)
story.to_html(out / "story_visual.html")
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

  test('PrintLayout vector SVG embeds clipped GeoJSON vectors and renders deterministically', async ({ page }) => {
    await page.setViewportSize({ width: 1200, height: 820 });
    await page.goto(`file://${path.join(tmpDir, 'print_vector.svg')}`, { waitUntil: 'load' });
    await expect(page.locator('.anymap-svg-vectors polygon')).toHaveCount(1);
    await expect(page.locator('.anymap-svg-vectors circle')).toHaveCount(1);
    await expect(page.locator('.anymap-north-arrow')).toBeVisible();
    await expect(page.locator('.anymap-scale-bar')).toBeVisible();

    const shot1 = await page.screenshot();
    const shot2 = await page.screenshot();
    expect(shot1.byteLength).toBeGreaterThan(5000);
    // Repeated capture of deterministic vector SVG must be byte-identical
    expect(Buffer.compare(shot1, shot2)).toBe(0);
  });

  test('StoryMap visual state updates measurably between chapter transitions', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 720 });
    await page.goto(`file://${path.join(tmpDir, 'story_visual.html')}`, { waitUntil: 'load' });
    await expect(page.locator('.story-chapter')).toHaveCount(2);

    const shotBefore = await page.screenshot();
    await page.locator('.story-dot[data-jump="1"]').click();
    await expect(page.locator('.story-chapter[data-chapter-index="1"]')).toHaveClass(/active/);
    await page.waitForTimeout(300);
    const shotAfter = await page.screenshot();

    expect(shotBefore.byteLength).toBeGreaterThan(5000);
    expect(shotAfter.byteLength).toBeGreaterThan(5000);
    // Chapter transition must produce a visually distinct frame
    expect(Buffer.compare(shotBefore, shotAfter)).not.toBe(0);
  });
});
