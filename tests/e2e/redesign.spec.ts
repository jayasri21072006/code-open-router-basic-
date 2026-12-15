import * as fs from 'node:fs';
import * as path from 'node:path';
import { expect, test, type Page } from '@playwright/test';

/**
 * Task 11.1 redesign assertions against the ACTUAL redesigned shell
 * (App.tsx 18:10 / Workspace.tsx 18:30, verified by live DOM probe):
 * dark sidebar (New Conversation / History / Settings + collapse),
 * glassy topbar with live BackendStatus ("checked … ago", 15s re-poll),
 * auto-open tuning workspace, two-column workspace (left Resume/JD/
 * analysis, right sticky Tailoring Instructions), full-width Preview &
 * Export, Settings = Appearance + Service Status.
 *
 * R5-R7 are EXPECTED-FAIL (test.fail) regression guards for brief-mandated
 * surfaces that the current frontend does not mount:
 *  - F1: conversational ChatPanel (composer / proposal cards / Apply).
 *  - F2: versions collapsible panel + sidebar "Version History" nav.
 *  - F3: Dashboard view + Projects list (replaced by auto-open workspace).
 * They fail today by design; if the frontend restores them, Playwright
 * reports an unexpected pass and the defect can be closed.
 */

const FIXTURES = path.resolve(__dirname, '..', 'fixtures');
const EVIDENCE = 'C:/Users/Jayasri t/AppData/Local/Temp/opencode/qa-evidence';

fs.mkdirSync(EVIDENCE, { recursive: true });

function shot(page: Page, name: string) {
  return page.screenshot({ path: `${EVIDENCE}/${name}`, fullPage: true });
}

/** Open a fresh workspace the redesign way: wait for auto-open, then
 *  click sidebar "New Conversation". Returns the project id. */
async function openFreshWorkspace(page: Page): Promise<string> {
  await page.goto('/');
  // Wait for auto-open to settle first (Task 11.2: with F5 fixed, clicking
  // New Conversation while auto-open is still in flight races selection —
  // the upload can land on the losing project and be remounted away).
  await expect(page.getByLabel('Upload resume (PDF or DOCX)')).toBeVisible({ timeout: 15_000 });
  // Enter via New Conversation for a deterministic fresh project.
  const asideBtn = page.locator('aside').getByRole('button', { name: 'New Conversation' });
  if (await asideBtn.isVisible()) {
    await asideBtn.click();
  } else {
    await page
      .getByRole('navigation', { name: 'Primary' })
      .getByRole('button', { name: 'New Conversation' })
      .click();
  }
  await page.waitForURL(/project=/, { timeout: 15_000 });
  const headerText = await page.getByText(/Project [0-9a-f-]{36}/).first().innerText();
  const idMatch = headerText.match(/[0-9a-f]{8}-[0-9a-f-]{27,}/);
  expect(idMatch, 'workspace header should expose the project id').toBeTruthy();
  return idMatch![0];
}

test('R1 sidebar: brand + nav labels + live health pill checked-ago', async ({ page }, testInfo) => {
  test.skip(testInfo.project.name !== 'desktop', 'desktop scenario');
  await page.goto('/');

  const sidebar = page.locator('aside');
  await expect(sidebar).toBeVisible();
  await expect(sidebar.getByText(/AI Resume/)).toBeVisible();
  await expect(sidebar.getByText(/Template-preserving resumes/)).toBeVisible();
  await expect(sidebar.getByRole('button', { name: 'New Conversation' })).toBeVisible();
  await expect(sidebar.getByRole('button', { name: 'History' })).toBeVisible();
  await expect(sidebar.getByRole('button', { name: 'Settings' })).toBeVisible();
  await expect(sidebar.getByRole('button', { name: /Collapse sidebar/ })).toBeVisible();

  // Live health pill in the topbar: online + recency text (15s re-poll).
  await expect(page.getByText(/Backend online/)).toBeVisible();
  await expect(page.getByText(/checked (just now|\d+s ago|\d+m ago)/)).toBeVisible();
  await shot(page, 'redesign-dashboard-sidebar.png');
});

test('R2 settings view: appearance + service status (gemini on, libreoffice off)', async ({ page }, testInfo) => {
  test.skip(testInfo.project.name !== 'desktop', 'desktop scenario');
  await page.goto('/');
  await page.locator('aside').getByRole('button', { name: 'Settings' }).click();

  await expect(page.getByRole('heading', { name: 'Settings', exact: true })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Appearance' })).toBeVisible();
  await page.getByRole('button', { name: 'Light (White)' }).click();
  await page.getByRole('button', { name: 'Dark' }).click();
  await page.getByRole('button', { name: 'Light (White)' }).click();

  await expect(page.getByRole('heading', { name: 'Service Status' })).toBeVisible();
  const main = page.getByRole('main');
  await expect(main.getByText(/Backend online/)).toBeVisible();
  // Live backend from .env: Gemini configured, LibreOffice unavailable.
  // Scoped to main: the topbar pill renders the same BackendStatus text.
  await expect(main.getByText(/Gemini configured/)).toBeVisible();
  await expect(main.getByText(/LibreOffice not available/)).toBeVisible();
  await shot(page, 'redesign-settings.png');
});

test('R3 workspace two-column (tailoring panel right of resume)', async ({ page }, testInfo) => {
  test.skip(testInfo.project.name !== 'desktop', 'desktop scenario');
  test.setTimeout(180_000);
  await openFreshWorkspace(page);

  await page.getByLabel('Upload resume (PDF or DOCX)').setInputFiles(path.join(FIXTURES, 'resume.docx'));
  await expect(page.getByText('Priya Sharma').first()).toBeVisible({ timeout: 60_000 });

  // Two-column: right-column panel heading sits right of the Resume panel.
  const resumeHeading = page.getByRole('heading', { name: 'Resume', exact: true });
  const tailorHeading = page.getByRole('heading', { name: 'Tailoring Instructions' });
  await expect(resumeHeading).toBeVisible();
  await expect(tailorHeading).toBeVisible();
  const resumeBox = await resumeHeading.boundingBox();
  const tailorBox = await tailorHeading.boundingBox();
  expect(resumeBox, 'resume heading box').toBeTruthy();
  expect(tailorBox, 'tailoring heading box').toBeTruthy();
  expect(tailorBox!.x).toBeGreaterThan(resumeBox!.x + 100);
  await shot(page, 'redesign-workspace-two-col.png');
});

test('R4 mobile: sidebar hidden, horizontal nav row visible', async ({ page }, testInfo) => {
  test.skip(testInfo.project.name !== 'mobile', 'mobile scenario');
  await page.goto('/');
  await expect(page.getByText(/Backend online/)).toBeVisible({ timeout: 30_000 });
  await expect(page.locator('aside')).toBeHidden();
  const mobileNav = page.getByRole('navigation', { name: 'Primary' });
  await expect(mobileNav.getByRole('button', { name: 'New Conversation' })).toBeVisible();
  await expect(mobileNav.getByRole('button', { name: 'History' })).toBeVisible();
  await expect(mobileNav.getByRole('button', { name: 'Settings' })).toBeVisible();
  await shot(page, 'redesign-mobile-nav.png');
});

test('R5 [DEFECT F1 expected-fail] conversational chat composer + proposal review mounted', async ({ page }, testInfo) => {
  test.skip(testInfo.project.name !== 'desktop', 'desktop scenario');
  test.fail(true, 'DEFECT F1 (frontend-developer): ChatPanel.tsx is never imported/mounted; no Message-the-assistant composer or proposal Apply flow in the workspace.');
  test.setTimeout(180_000);
  await openFreshWorkspace(page);
  await page.getByLabel('Upload resume (PDF or DOCX)').setInputFiles(path.join(FIXTURES, 'resume.docx'));
  await expect(page.getByText('Priya Sharma').first()).toBeVisible({ timeout: 60_000 });
  await expect(page.getByLabel('Message the assistant')).toBeVisible({ timeout: 15_000 });
});

test('R6 [DEFECT F2 expected-fail] versions collapsible panel + sidebar Version History', async ({ page }, testInfo) => {
  test.skip(testInfo.project.name !== 'desktop', 'desktop scenario');
  test.fail(true, 'DEFECT F2 (frontend-developer): no versions list/collapsible is rendered and expandVersionsSignal is ignored (Workspace.tsx _expandVersionsSignal); no sidebar Version History nav.');
  test.setTimeout(180_000);
  await openFreshWorkspace(page);
  await page.getByLabel('Upload resume (PDF or DOCX)').setInputFiles(path.join(FIXTURES, 'resume.docx'));
  await expect(page.getByText('Priya Sharma').first()).toBeVisible({ timeout: 60_000 });
  await expect(page.locator('aside').getByRole('button', { name: /Version History/ })).toBeVisible({
    timeout: 15_000,
  });
  const toggle = page.getByRole('button', { name: 'Show version history' });
  await expect(toggle).toBeVisible();
  await expect(toggle).toHaveAttribute('aria-expanded', 'false');
});

test('R8 fresh load settles — not stuck on Preparing Resume Tuner… (F5 regression guard)', async ({ page }, testInfo) => {
  test.skip(testInfo.project.name !== 'desktop', 'desktop scenario');
  test.setTimeout(120_000);
  // Brand-new context (each test gets one): first load must settle into the
  // workspace shell within 15s — the Task 11.1 F5 deadlock left it stuck.
  await page.goto('/');
  await expect(page.getByLabel('Upload resume (PDF or DOCX)')).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText(/Preparing Resume Tuner/)).toHaveCount(0);
  await expect(page.locator('aside').getByRole('button', { name: 'New Conversation' })).toBeVisible();
  await shot(page, 'fixverify-fresh-load.png');

  // Back-to-dashboard equivalent in the current shell: clearing the project
  // re-triggers auto-open, which must settle again within 10s.
  await page.getByRole('button', { name: /Back to dashboard/ }).click();
  await expect(page.getByLabel('Upload resume (PDF or DOCX)')).toBeVisible({ timeout: 10_000 });
  await expect(page.getByText(/Preparing Resume Tuner/)).toHaveCount(0);
  await shot(page, 'fixverify-after-back.png');
});

test('R7 [DEFECT F3 expected-fail] Dashboard view with project list', async ({ page }, testInfo) => {
  test.skip(testInfo.project.name !== 'desktop', 'desktop scenario');
  test.fail(true, 'DEFECT F3 (frontend-developer): Dashboard.tsx is never imported; App auto-opens the latest tuning workspace instead of showing a Dashboard/Projects view.');
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible({ timeout: 15_000 });
});
