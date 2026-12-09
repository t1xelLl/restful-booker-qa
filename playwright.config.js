const { defineConfig } = require('@playwright/test');

const profile = process.env.TEST_PROFILE || 'public-smoke';
const isPublic = profile.startsWith('public-');
const q = process.env.TEST_Q === '1';
const baseURL = process.env.BASE_URL || (isPublic ? 'https://automationintesting.online' : '');
if (!['public-smoke', 'public-booking', 'isolated-regression'].includes(profile)) {
  throw new Error('Unknown TEST_PROFILE');
}
if (!baseURL || !['http:', 'https:'].includes(new URL(baseURL).protocol)) {
  throw new Error('Set BASE_URL to an HTTP(S) application origin');
}
if (!isPublic && new URL(baseURL).hostname.replace(/\.$/, '') === 'automationintesting.online') {
  throw new Error('Isolated regression requires a separate stand');
}
if (q && isPublic) throw new Error('TEST_Q requires isolated-regression');

module.exports = defineConfig({
  testDir: './tests/ui',
  grep: profile === 'public-smoke' ? /@smoke\b/ : profile === 'public-booking' ? /@public-write\b/ : q ? /@q\b/ : undefined,
  grepInvert: q ? undefined : /@q\b/,
  workers: 1,
  retries: 0,
  timeout: 35_000,
  outputDir: process.env.UI_OUTPUT_DIR || 'artifacts/ui-browser',
  reporter: [
    ['list'],
    ['allure-playwright', {
      resultsDir: process.env.ALLURE_UI_RESULTS_DIR || 'artifacts/allure-results/ui',
      detail: false,
      suiteTitle: false,
    }],
    ['junit', { outputFile: process.env.UI_JUNIT || 'artifacts/ui-junit.xml', includeAnnotations: true }],
    ['html', { outputFolder: process.env.UI_HTML || 'artifacts/ui-html', open: 'never' }],
  ],
  use: {
    baseURL,
    browserName: 'chromium',
    timezoneId: process.env.TEST_TIMEZONE || 'UTC',
    trace: isPublic ? 'retain-on-failure' : 'off',
    screenshot: isPublic ? 'only-on-failure' : 'off',
  },
});
