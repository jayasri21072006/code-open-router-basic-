import { defineConfig, devices } from '@playwright/test';

/**
 * Task 11 Playwright config. Runner: `npm i --no-save @playwright/test`
 * from frontend/ (package.json untouched), system Chrome via
 * `channel: 'chrome'` (no browser download). Run from frontend/:
 *   npx playwright test --config ../tests/playwright.config.ts
 * Servers (backend :8000 with temp QA DB, frontend dev :5173) are started
 * externally by the QA runbook, not by webServer here.
 */
const EVIDENCE_DIR =
  'C:/Users/Jayasri t/AppData/Local/Temp/opencode/qa-evidence';

export default defineConfig({
  testDir: './e2e',
  timeout: 120_000,
  expect: { timeout: 15_000 },
  actionTimeout: 30_000,
  workers: 1,
  fullyParallel: false,
  retries: 0,
  // Traces/reports go to D: (tests/.pw-artifacts): C: is nearly full and
  // trace zips are the large artifacts. Evidence screenshots/downloads
  // (small) stay under Temp/opencode/qa-evidence per the QA runbook.
  reporter: [['list'], ['html', { outputFolder: 'D:/agentic project/tests/.pw-artifacts/playwright-report', open: 'never' }]],
  outputDir: 'D:/agentic project/tests/.pw-artifacts/test-results',
  use: {
    // Task 11.1 relaunch: backend is started by QA with
    // FRONTEND_ORIGIN=http://127.0.0.1:5173, so the browser origin must be
    // 127.0.0.1 (not localhost) or API calls fail CORS in-browser.
    baseURL: 'http://127.0.0.1:5173',
    screenshot: 'only-on-failure',
    trace: 'retain-on-failure',
    /* Collect download behaviour deterministically in-test. */
    acceptDownloads: true,
  },
  projects: [
    {
      name: 'desktop',
      use: { ...devices['Desktop Chrome'], channel: 'chrome' },
    },
    {
      name: 'mobile',
      use: {
        ...devices['Pixel 5'],
        channel: 'chrome',
        viewport: { width: 375, height: 667 },
        isMobile: true,
        hasTouch: true,
      },
    },
  ],
});
