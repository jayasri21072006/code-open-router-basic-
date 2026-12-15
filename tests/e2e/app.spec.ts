import { execFileSync } from 'node:child_process';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { expect, test, type Page } from '@playwright/test';

/**
 * Task 11.1 browser E2E (scenarios 1-12) against the REDESIGNED frontend
 * (App.tsx 18:10 / Workspace.tsx 18:30 — after the first 17:37 draft).
 * Semantic locators only (role/label/placeholder), web-first assertions,
 * no sleeps. Desktop project runs scenarios 1-11; mobile runs scenario 12.
 *
 * Redesign realities encoded here (verified live by DOM probe 2026-12-14):
 *  - No Dashboard view: `/` auto-opens the latest project (creates
 *    "Resume Tuning Session" on an empty DB). A FRESH project is started
 *    via the sidebar/mobile-nav "New Conversation" button.
 *  - The conversational ChatPanel (composer "Message the assistant",
 *    proposal cards, "Apply N edit(s)") is NOT mounted anywhere
 *    (DEFECT F1, owner frontend-developer). The mounted live-Gemini flow
 *    is Workspace "Tailoring Instructions": textarea + "Tailor Resume",
 *    which sends a chat turn and auto-applies any proposal server-side.
 *    Scenarios 6-7 exercise THAT flow; absence of the chat composer is
 *    probed-logged in scenario 6 and asserted as expected-fail in
 *    redesign.spec.ts R5.
 *  - No versions list/collapsible is rendered (DEFECT F2). Durable version
 *    evidence is the "Current (vN)" toggle that appears once v2 exists.
 *  - Upload errors render the server message + real code in the alert
 *    text (Workspace bypasses friendlyError(): generic UPLOAD_FAILED
 *    suffix). Scenario 11 asserts the real codes (DEFECT F4, minor).
 * Scenario 6 uses the LIVE Gemini backend (.env key) — latency/quota are
 * reported as observed, never mocked here.
 * Run: from frontend/  npx playwright test --config ../tests/playwright.config.ts
 */

const FIXTURES = path.resolve(__dirname, '..', 'fixtures');
const EVIDENCE = 'C:/Users/Jayasri t/AppData/Local/Temp/opencode/qa-evidence';
const PYTHON = 'D:/agentic project/.venv/Scripts/python.exe';
const RUN = String(Date.now()).slice(-6);

fs.mkdirSync(EVIDENCE, { recursive: true });

const JD_TEXT = fs.readFileSync(path.join(FIXTURES, 'jd.txt'), 'utf8');

let docxWorkspaceUrl = '';
let pdfWorkspaceUrl = '';

/** Persist workspace URLs across tests (module state alone is brittle with
 *  worker recycling): a tiny JSON file in the evidence dir is the backup. */
const STATE_FILE = `${EVIDENCE}/e2e-state.json`;
function rememberWorkspace(key: string, url: string): void {
  try {
    let state: Record<string, string> = {};
    try {
      state = JSON.parse(fs.readFileSync(STATE_FILE, 'utf8')) as Record<string, string>;
    } catch {
      state = {};
    }
    state[key] = url;
    fs.writeFileSync(STATE_FILE, JSON.stringify(state, null, 2));
  } catch {
    /* module variable still holds it for this worker */
  }
}
function recallWorkspace(key: string): string {
  const fromModule = key === 'docx' ? docxWorkspaceUrl : pdfWorkspaceUrl;
  if (fromModule) return fromModule;
  try {
    const state = JSON.parse(fs.readFileSync(STATE_FILE, 'utf8')) as Record<string, string>;
    return state[key] ?? '';
  } catch {
    return '';
  }
}

/**
 * Fresh-project entry under the redesign: `/` auto-opens a workspace, so
 * wait for it to mount (avoids the auto-open race), then click
 * "New Conversation" (creates + opens a brand-new project) and rebuild
 * the canonical ?project= URL from the workspace header id.
 * `title` is kept for scenario readability/log identity; the redesign
 * always titles these "Resume Tuning Session".
 */
async function createProjectViaUi(page: Page, title: string): Promise<string> {
  void title;
  await page.goto('/');
  await expect(page.getByText(/Backend online/)).toBeVisible({ timeout: 30_000 });
  // Wait for auto-open to settle before clicking (Task 11.2 race guard:
  // with F5 fixed, an in-flight auto-open can flip the selected project
  // and remount away an upload started mid-race).
  await expect(page.getByLabel('Upload resume (PDF or DOCX)')).toBeVisible({ timeout: 15_000 });
  // Entry via "New Conversation" (deterministic fresh project). The F5
  // auto-open deadlock that once forced this path was fixed in Task 11.2
  // (guarded permanently by redesign.spec.ts R8); clicking NC directly
  // remains the fastest deterministic fresh-project entry.

  const asideBtn = page.locator('aside').getByRole('button', { name: 'New Conversation' });
  if (await asideBtn.isVisible()) {
    await asideBtn.click();
  } else {
    await page
      .getByRole('navigation', { name: 'Primary' })
      .getByRole('button', { name: 'New Conversation' })
      .click();
  }
  await expect(page.getByRole('button', { name: /Back to dashboard/ })).toBeVisible({
    timeout: 30_000,
  });
  await page.waitForURL(/project=/, { timeout: 15_000 });
  const headerText = await page.getByText(/Project [0-9a-f-]{36}/).first().innerText();
  const idMatch = headerText.match(/[0-9a-f]{8}-[0-9a-f-]{27,}/);
  expect(idMatch, 'workspace header should expose the project id').toBeTruthy();
  return `${new URL(page.url()).origin}/?project=${idMatch![0]}`;
}

async function uploadResume(page: Page, fixture: string): Promise<void> {
  await page.getByLabel('Upload resume (PDF or DOCX)').setInputFiles(path.join(FIXTURES, fixture));
  await expect(page.getByText('Priya Sharma').first()).toBeVisible({ timeout: 60_000 });
}

function shot(page: Page, name: string) {
  return page.screenshot({ path: `${EVIDENCE}/${name}`, fullPage: true });
}

const TAILOR_TEXTAREA = /Give more importance to Python, SQL/;

/**
 * Wait for the Tailoring Instructions flow to finish. The click handler
 * either toasts ("Resume tailored — ..." / "Instructions processed." —
 * role=status, auto-dismiss ~4.5s, so poll promptly) or surfaces the
 * error in the panel ErrorBanner (role=alert). Live Gemini can take
 * minutes; poll state, never sleep a fixed duration.
 */
async function waitForTailorOutcome(page: Page): Promise<void> {
  let lastAlert = '';
  const state = async (): Promise<'done' | 'error' | 'waiting'> => {
    const toasts = await page.getByRole('status').allTextContents();
    if (toasts.some((t) => /Resume tailored|Instructions processed/.test(t))) return 'done';
    const alerts = (await page.getByRole('alert').allTextContents()).filter((t) => t.trim());
    if (alerts.length > 0) {
      lastAlert = alerts[0];
      return 'error';
    }
    return 'waiting';
  };
  const outcome = await expect
    .poll(state, { timeout: 300_000, intervals: [250, 500, 1000, 2000, 5000] })
    .not.toBe('waiting')
    .then(() => state())
    .catch(() => state());
  expect(outcome, `tailor turn should end with a success toast (last alert: ${lastAlert})`).toBe(
    'done',
  );
}

async function runTailor(page: Page, instruction: string): Promise<void> {
  const composer = page.getByPlaceholder(TAILOR_TEXTAREA);
  await expect(composer).toBeEnabled({ timeout: 30_000 });
  await composer.fill(instruction);
  await page.getByRole('button', { name: 'Tailor Resume' }).click();
  // No assertion on the transient "Tailoring resume…" busy label (a very
  // fast reply could revert it before a poll observes it); the toast/alert
  // outcome below is the real gate.
  await waitForTailorOutcome(page);
}

// ---------------------------------------------------------------------------
test('1 app shell + backend health online -> workspace via New Conversation', async ({ page }, testInfo) => {
  test.skip(testInfo.project.name !== 'desktop', 'desktop scenario');
  await page.goto('/');
  await expect(page.getByText(/Backend online/)).toBeVisible();
  await expect(page.getByText(/Gemini configured/)).toBeVisible();
  await expect(page.getByText(/LibreOffice not available/)).toBeVisible();
  // Redesign: no Dashboard view. Entering via New Conversation must mount
  // the workspace (fresh-load auto-open settle is guarded by R8).
  await page.locator('aside').getByRole('button', { name: 'New Conversation' }).click();
  await expect(page.getByLabel('Upload resume (PDF or DOCX)')).toBeVisible({ timeout: 30_000 });
  await shot(page, 'redesign-dashboard.png');
});

test('2 upload PDF resume into a new project -> parsed view', async ({ page }, testInfo) => {
  test.skip(testInfo.project.name !== 'desktop', 'desktop scenario');
  pdfWorkspaceUrl = await createProjectViaUi(page, `QA E2E PDF ${RUN}`);
  rememberWorkspace('pdf', pdfWorkspaceUrl);
  await uploadResume(page, 'resume.pdf');
  await expect(page.getByRole('heading', { name: 'Skills' })).toBeVisible();
  // No versions list is rendered anymore (DEFECT F2); the workspace header
  // carries the durable "resume version current" marker instead.
  await expect(page.getByText(/resume version current/)).toBeVisible();
  await shot(page, 'redesign-workspace-pdf.png');
});

test('3 new project upload DOCX resume -> parsed view', async ({ page }, testInfo) => {
  test.skip(testInfo.project.name !== 'desktop', 'desktop scenario');
  docxWorkspaceUrl = await createProjectViaUi(page, `QA E2E DOCX ${RUN}`);
  rememberWorkspace('docx', docxWorkspaceUrl);
  await uploadResume(page, 'resume.docx');
  await expect(page.getByRole('heading', { name: 'Skills' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Experience' })).toBeVisible();
  await expect(page.getByText(/resume version current/)).toBeVisible();
  await shot(page, 'redesign-workspace.png');
});

test('4 enter JD by textarea (save + chips) and by file upload', async ({ page }, testInfo) => {
  test.skip(testInfo.project.name !== 'desktop', 'desktop scenario');
  const wsUrl = recallWorkspace('docx');
  expect(wsUrl, 'docx workspace URL from scenario 3').toContain('project=');
  await page.goto(wsUrl);
  await page.getByLabel('Paste a job description').fill(JD_TEXT);
  await page.getByRole('button', { name: 'Save job description' }).click();
  await expect(page.getByText(/Current job description/)).toBeVisible();
  await expect(page.getByText('Required skills', { exact: true })).toBeVisible();
  await expect(page.getByText('Python', { exact: true }).first()).toBeVisible();

  // File variant: jd.txt becomes the active JD with the same parsed chips.
  await page.getByLabel(/upload a job description file/).setInputFiles(path.join(FIXTURES, 'jd.txt'));
  await expect(page.getByText(/Current job description/)).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText('Python', { exact: true }).first()).toBeVisible();
});

test('5 run matching -> estimate + breakdown visible (not an ATS claim)', async ({ page }, testInfo) => {
  test.skip(testInfo.project.name !== 'desktop', 'desktop scenario');
  const wsUrl = recallWorkspace('docx');
  expect(wsUrl, 'docx workspace URL from scenario 3').toContain('project=');
  await page.goto(wsUrl);
  await page.getByRole('button', { name: 'Run matching' }).click();
  await expect(page.getByText(/compatibility estimate/)).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText(/\/ 100/)).toBeVisible();
  await expect(page.getByText('Score breakdown', { exact: true })).toBeVisible();
  await expect(page.getByText(/not an official ATS score/)).toBeVisible();
  // No standalone "ATS score" label is presented as the product claim.
  await expect(page.getByText('ATS score', { exact: true })).toHaveCount(0);
});

test('6 chat (live Gemini): tailor instruction -> success toast (proposal card absent, F1)', async ({ page }, testInfo) => {
  test.skip(testInfo.project.name !== 'desktop', 'desktop scenario');
  test.setTimeout(600_000);
  const wsUrl = recallWorkspace('docx');
  expect(wsUrl, 'docx workspace URL from scenario 3').toContain('project=');
  await page.goto(wsUrl);
  // DEFECT F1 probe (evidence for the report): the conversational composer
  // from ChatPanel.tsx ("Message the assistant") is not mounted; the
  // redesign replaced proposal review with one-shot auto-apply tailoring.
  const chatComposerCount = await page.getByLabel('Message the assistant').count();
  console.log(`[scenario 6] 'Message the assistant' composer count = ${chatComposerCount} (0 => DEFECT F1)`);
  const applyCount = await page.getByRole('button', { name: /Apply \d+ edit/ }).count();
  console.log(`[scenario 6] 'Apply N edit(s)' buttons count = ${applyCount} (0 => DEFECT F1)`);
  await runTailor(
    page,
    'Please propose a replacement edit for my Summary section: rewrite it in one or two sentences emphasising my Python data pipelines and FastAPI services, using only facts already in my resume.',
  );
  await shot(page, 'redesign-chat.png');
});

test('7 tailor produced a new resume version (durable v2 toggle visible)', async ({ page }, testInfo) => {
  test.skip(testInfo.project.name !== 'desktop', 'desktop scenario');
  test.setTimeout(600_000);
  const wsUrl = recallWorkspace('docx');
  expect(wsUrl, 'docx workspace URL from scenario 3').toContain('project=');
  await page.goto(wsUrl);
  const versionToggle = page.getByRole('button', { name: /Current \(v[2-9]\d*\)/ });
  let hasV2 = true;
  try {
    await expect(versionToggle).toBeVisible({ timeout: 20_000 });
  } catch {
    hasV2 = false;
  }
  if (!hasV2) {
    // First tailor may have applied zero edits (nothing to change); ask for
    // a concrete skills-emphasis edit and re-check the durable version.
    console.log('[scenario 7] no v2 yet after scenario 6 — running second tailor instruction');
    await runTailor(page, 'Emphasise Python, SQL and FastAPI in my skills section, using only skills already in my resume.');
    await expect(versionToggle).toBeVisible({ timeout: 60_000 });
  }
  await expect(page.getByRole('button', { name: 'Original vs Refined' })).toBeVisible();
  await shot(page, 'redesign-after-apply.png');
});

test('8 generate -> accept unverified flow -> succeeded (unverified labelled)', async ({ page }, testInfo) => {
  test.skip(testInfo.project.name !== 'desktop', 'desktop scenario');
  test.setTimeout(240_000);
  const wsUrl = recallWorkspace('docx');
  expect(wsUrl, 'docx workspace URL from scenario 3').toContain('project=');
  await page.goto(wsUrl);
  await expect(page.getByRole('heading', { name: 'Preview & Export' })).toBeVisible();
  await page.getByRole('button', { name: 'Generate final resume' }).click();
  await expect(page.getByText('The DOCX page count could not be verified')).toBeVisible({
    timeout: 120_000,
  });
  await page.getByRole('button', { name: /Generate anyway/ }).click();
  await expect(page.getByText('Page count unverified').first()).toBeVisible({ timeout: 120_000 });
  await expect(page.getByRole('link', { name: 'Download PDF' })).toBeVisible();
  await expect(page.getByRole('link', { name: 'Download DOCX' })).toBeVisible();
});

test('9 preview iframe visible for the generated PDF', async ({ page }, testInfo) => {
  test.skip(testInfo.project.name !== 'desktop', 'desktop scenario');
  const wsUrl = recallWorkspace('docx');
  expect(wsUrl, 'docx workspace URL from scenario 3').toContain('project=');
  await page.goto(wsUrl);
  const generateButton = page.getByRole('button', { name: /Generate final resume|Regenerate final resume/ });
  await generateButton.click();
  await expect(page.getByText('The DOCX page count could not be verified')).toBeVisible({
    timeout: 120_000,
  });
  await page.getByRole('button', { name: /Generate anyway/ }).click();
  const frame = page.getByTitle('Generated resume PDF preview');
  await expect(frame).toBeVisible({ timeout: 60_000 });
  await shot(page, 'redesign-generation-preview.png');
});

test('10 downloads PDF + DOCX -> magic, page count 1, content equivalence', async ({ page }, testInfo) => {
  test.skip(testInfo.project.name !== 'desktop', 'desktop scenario');
  test.setTimeout(300_000);
  const wsUrl = recallWorkspace('docx');
  expect(wsUrl, 'docx workspace URL from scenario 3').toContain('project=');
  await page.goto(wsUrl);
  await page.getByRole('button', { name: /Generate final resume|Regenerate final resume/ }).click();
  await expect(page.getByText('The DOCX page count could not be verified')).toBeVisible({
    timeout: 120_000,
  });
  await page.getByRole('button', { name: /Generate anyway/ }).click();
  await expect(page.getByRole('link', { name: 'Download PDF' })).toBeVisible({ timeout: 120_000 });

  const pdfPath = `${EVIDENCE}/downloaded-resume.pdf`;
  const docxPath = `${EVIDENCE}/downloaded-resume.docx`;

  const [pdfDownload] = await Promise.all([
    page.waitForEvent('download'),
    page.getByRole('link', { name: 'Download PDF' }).click(),
  ]);
  await pdfDownload.saveAs(pdfPath);

  const [docxDownload] = await Promise.all([
    page.waitForEvent('download'),
    page.getByRole('link', { name: 'Download DOCX' }).click(),
  ]);
  await docxDownload.saveAs(docxPath);

  const pdfBytes = fs.readFileSync(pdfPath);
  expect(pdfBytes.subarray(0, 4).toString('latin1')).toBe('%PDF');

  // Post-step in the venv Python: PyMuPDF page count + DOCX zip/text checks.
  const pyCode = [
    'import sys, json, zipfile',
    'import fitz',
    'from docx import Document',
    'pdf_path, docx_path = sys.argv[1], sys.argv[2]',
    'pdf_doc = fitz.open(pdf_path)',
    'pdf_text = "\\n".join(p.get_text() for p in pdf_doc)',
    'docx_text = "\\n".join(p.text for p in Document(docx_path).paragraphs)',
    'out = {',
    '  "pdf_pages": pdf_doc.page_count,',
    '  "pdf_has_name": "Priya Sharma" in pdf_text,',
    '  "pdf_has_python": "Python" in pdf_text,',
    '  "docx_is_zip": zipfile.is_zipfile(docx_path),',
    '  "docx_has_name": "Priya Sharma" in docx_text,',
    '  "docx_has_python": "Python" in docx_text,',
    '}',
    'print(json.dumps(out))',
  ].join('\n');
  const stdout = execFileSync(PYTHON, ['-c', pyCode, pdfPath, docxPath], { encoding: 'utf8' });
  const facts = JSON.parse(stdout.trim().split(/\r?\n/).pop() ?? '{}');
  expect(facts.pdf_pages).toBe(1);
  expect(facts.pdf_has_name).toBe(true);
  expect(facts.pdf_has_python).toBe(true);
  expect(facts.docx_is_zip).toBe(true);
  expect(facts.docx_has_name).toBe(true);
  expect(facts.docx_has_python).toBe(true);
});

test('11 invalid uploads (.txt resume + corrupt .pdf) -> error banners, no crash', async ({ page }, testInfo) => {
  test.skip(testInfo.project.name !== 'desktop', 'desktop scenario');
  const workspace = await createProjectViaUi(page, `QA E2E Invalid ${RUN}`);
  const input = page.getByLabel('Upload resume (PDF or DOCX)');

  await input.setInputFiles({
    name: 'notes.txt',
    mimeType: 'text/plain',
    buffer: Buffer.from('this is not a resume'),
  });
  // Task 11.2 F4 fix: Workspace resume-upload now uses friendlyError() —
  // friendly primary text + subtle technical code span, no generic
  // UPLOAD_FAILED suffix.
  const txtAlert = page
    .getByRole('alert')
    .filter({ hasText: 'Please upload your resume as a PDF or DOCX file.' });
  await expect(txtAlert).toBeVisible({ timeout: 60_000 });
  await expect(txtAlert).toContainText('(UNSUPPORTED_MEDIA_TYPE)');
  await expect(txtAlert).not.toContainText('UPLOAD_FAILED');
  await shot(page, 'fixverify-friendly-upload-error.png');

  await input.setInputFiles(path.join(FIXTURES, 'corrupt.pdf'));
  const corruptAlert = page.getByRole('alert').filter({ hasText: /looks damaged/ });
  await expect(corruptAlert).toBeVisible({ timeout: 60_000 });
  await expect(corruptAlert).toContainText('(CORRUPT_DOCUMENT)');
  await expect(corruptAlert).not.toContainText('UPLOAD_FAILED');

  // Same friendly treatment on the JD file path (already friendlyError-based).
  await page
    .getByLabel(/upload a job description file/)
    .setInputFiles(path.join(FIXTURES, 'corrupt.pdf'));
  const jdCorruptAlert = page.getByRole('alert').filter({ hasText: /looks damaged/ });
  await expect(jdCorruptAlert).toBeVisible({ timeout: 60_000 });
  await expect(jdCorruptAlert).toContainText('(CORRUPT_DOCUMENT)');

  await expect(page.getByText(/No resume uploaded yet/)).toBeVisible();
  await page.getByRole('button', { name: /Back to dashboard/ }).click();
  // Redesign: backing out returns to the auto-opened tuning workspace
  // (F5 settle after Back is guarded by R8) — shell must stay alive with
  // entry actions reachable, which is what we assert here.
  await expect(page.getByText(/Backend online/)).toBeVisible({ timeout: 30_000 });
  await expect(page.locator('aside').getByRole('button', { name: 'New Conversation' })).toBeVisible();
  await shot(page, 'redesign-invalid-uploads.png');
  expect(workspace).toContain('project=');
});

test('12 mobile: workspace via nav, no horizontal overflow, tailor reachable', async ({ page }, testInfo) => {
  test.skip(testInfo.project.name !== 'mobile', 'mobile scenario');
  test.setTimeout(180_000);
  await page.goto('/');
  await expect(page.getByText(/Backend online/)).toBeVisible();
  let overflow = await page.evaluate(() => ({
    scrollWidth: document.documentElement.scrollWidth,
    innerWidth: window.innerWidth,
  }));
  expect(overflow.scrollWidth).toBeLessThanOrEqual(overflow.innerWidth + 1);

  const workspace = await createProjectViaUi(page, `QA E2E Mobile ${RUN}`);
  await uploadResume(page, 'resume.docx');
  await expect(page.getByRole('heading', { name: 'Skills' })).toBeVisible();

  overflow = await page.evaluate(() => ({
    scrollWidth: document.documentElement.scrollWidth,
    innerWidth: window.innerWidth,
  }));
  expect(overflow.scrollWidth).toBeLessThanOrEqual(overflow.innerWidth + 1);

  // ChatPanel is not mounted (DEFECT F1); the mounted AI surface is the
  // Tailoring Instructions composer — assert it is reachable + usable.
  const composer = page.getByPlaceholder(TAILOR_TEXTAREA);
  await expect(composer).toBeVisible();
  await expect(composer).toBeEnabled();
  await composer.fill('Emphasise Python in my skills section');
  await expect(page.getByRole('button', { name: 'Tailor Resume' })).toBeEnabled();
  await shot(page, 'redesign-mobile-workspace.png');
  expect(workspace).toContain('project=');
});
