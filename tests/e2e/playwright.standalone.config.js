const { defineConfig } = require('@playwright/test');

module.exports = defineConfig({
  testDir: '.',
  testMatch: [
    'standalone-backends.test.ts',
    'layer-control.test.ts',
    'visual-regression.test.ts',
    'googlemaps.test.ts',
    'rustgis.test.ts',
    'arcgis.test.ts',
    'd3geo.test.ts',
    'globegl.test.ts',
    'azuremaps.test.ts',
    'echarts.test.ts',
  ],
  timeout: 90000,
  retries: 0,
  workers: 1,
  use: {
    headless: true,
    launchOptions: {
      args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-webgl'],
    },
  },
});
