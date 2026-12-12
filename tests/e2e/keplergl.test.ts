import { test, expect, type Page } from '@playwright/test';
import path from 'path';
import { deleteFile, openNotebook, runAllCells, uploadNotebook } from './helpers/jupyter';

const notebook = 'test_keplergl.ipynb';
const output = 'test_keplergl.html';

async function checkMap(page: Page) {
  const map = page.frameLocator('iframe[title="Kepler.gl"]');
  await expect(map.locator('canvas').first()).toBeVisible({ timeout: 30000 });
  await expect(map.getByText('sites', { exact: true })).toBeVisible();
  await expect(map.getByText('station', { exact: true })).toBeVisible();
  await expect(map.locator('input[value="Field sites"]')).toBeVisible();
  await map.locator('[data-for="filter-nav"]').click();
  await expect(map.getByText('score', { exact: true })).toBeVisible();
  await map.locator('[data-for="layer-nav"]').click();
}

test('Kepler.gl renders live notebook updates and standalone HTML', async ({ page, context }) => {
  await uploadNotebook(page, path.resolve(__dirname, 'notebooks/keplergl.ipynb'), notebook);
  try {
    await openNotebook(page, notebook);
    const buildDialog = page.getByRole('dialog').filter({ hasText: 'Build Recommended' });
    if (await buildDialog.isVisible()) {
      await buildDialog.getByRole('button', { name: 'Cancel' }).click();
    }
    await runAllCells(page);
    const map = page.frameLocator('iframe[title="Kepler.gl"]');
    await expect(map.locator('canvas').first()).toBeVisible({ timeout: 30000 });
    await page.getByRole('button', { name: 'Load sites' }).click();
    await checkMap(page);
    await page.getByRole('button', { name: 'Remove station' }).click();
    await expect(map.getByText('station', { exact: true })).toHaveCount(0);
    const label = map.locator('input[value="Field sites"]');
    await label.click();
    await label.fill('Updated sites');
    await page.keyboard.press('Enter');
    await expect(page.getByRole('button', { name: 'Synced' })).toBeVisible();
    const exported = await context.newPage();
    const response = await page.request.get('/files/' + output);
    expect(response.ok()).toBeTruthy();
    await exported.setContent(await response.text());
    await checkMap(exported);
  } finally {
    await deleteFile(page, notebook);
    await deleteFile(page, output);
  }
});
