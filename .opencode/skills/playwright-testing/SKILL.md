---
name: playwright-testing
description: Use when browser-testing AI Resume Architect with Playwright — E2E workflows, reliable locators, file uploads, downloads, screenshots, responsive/mobile checks, API requests, and debugging.
---

# Playwright Testing — Real-Browser E2E for AI Resume Architect

## When to use
QA/frontend verification of real user journeys in a browser: upload → JD → match → chat edit →
generate → download. Also when debugging UI behaviour that unit tests cannot see.

## Two Playwrights — don't confuse them
1. **Playwright Test (runner):** installed in the frontend test setup (`@playwright/test`), used in CI and `npx playwright test`. Deterministic, headless by default.
2. **Playwright MCP server:** already configured for this project in `.opencode/opencode.jsonc` (`mcp.servers.playwright` → `npx -y @playwright/mcp@latest`, verified `✓ connected`). Lets an agent drive a real browser interactively — open pages, click, fill, upload, snapshot, screenshot — for exploratory/manual verification. Tools are exposed per server (discover them; don't hardcode names across servers — see mcp-integration skill).
Use the MCP for "show me / check this page"; use the test runner for repeatable regression suites. Neither replaces backend pytest (see software-testing skill).

## Installation & configuration (when the runner phase arrives — Phase 7/8)
- `npm i -D @playwright/test` then `npx playwright install chromium` (add firefox/webkit only for cross-browser runs).
- `playwright.config.ts`: `baseURL` from env (default the Vite dev server), `testDir: './tests/e2e'`, projects: `chromium` desktop + a mobile Pixel context; `reporter: 'html'` locally, list+JSON in CI; `trace: 'retain-on-failure'`, `screenshot: 'only-on-failure'`.
- Headless in CI by default; headed (`headed: true` / `--headed`) only for local debugging sessions.

## Reliable locators (the core discipline)
Prefer, in order: `getByRole('button', { name: 'Generate resume' })` → `getByLabel(...)` →
`getByPlaceholder(...)` → `getByTestId(...)`. Avoid CSS/XPath chains, nth-child, and text-in-deep-DOM selectors — they break on every layout tweak.
- Require accessible names in the UI itself: icon buttons need `aria-label`, inputs need `<label>`/`aria-labelledby` — if a locator can't be written semantically, fix the markup (frontend-developer's job), don't fall back to a fragile selector.
- Scope locators to a region first: `page.getByRole('region', { name: 'AI chat' }).getByRole('button', …)`.
- Auto-waiting: use web-first assertions (`expect(locator).toBeVisible()`, `await expect.poll(...)`) — never `waitForTimeout`.

## Playwright Test example (upload → generate → download)
```ts
import { test, expect } from '@playwright/test';

test('tailored resume: upload, JD, generate, download one-page PDF', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: 'New resume project' }).click();

  // File upload: set input files on the (possibly visually hidden) input
  await page.getByLabel('Resume file').setInputFiles('tests/fixtures/resume.pdf');
  await expect(page.getByText('Resume parsed')).toBeVisible();

  await page.getByLabel('Job description').fill(JD_TEXT);
  await page.getByRole('button', { name: 'Analyse match' }).click();
  await expect(page.getByText(/compatibility/i)).toBeVisible();

  // Chat: send instruction, wait for the proposed-edit card (not a fixed sleep)
  await page.getByLabel('Message the AI').fill('Emphasise Python and SQL');
  await page.getByRole('button', { name: 'Send' }).click();
  await expect(page.getByRole('button', { name: 'Apply changes' })).toBeVisible({ timeout: 30_000 });

  await page.getByRole('button', { name: 'Generate resume' }).click();
  await expect(page.getByText(/one-page verified|page count unverified/i)).toBeVisible({ timeout: 60_000 });

  const [pdf] = await Promise.all([
    page.waitForEvent('download'),
    page.getByRole('button', { name: 'Download PDF' }).click(),
  ]);
  await pdf.saveAs('/tmp/out.pdf'); // then assert page count in a follow-up step (PyMuPDF in pytest, or pdf parse in node)
});
```

## Core interactions checklist-by-topic
- **Navigation:** assert URL/title after each route change; use `waitForURL` over sleeps.
- **Forms/dropdowns:** `fill()` for inputs, `selectOption()` for native `<select>`, click-then-click for custom dropdowns (verify option visible first).
- **File uploads:** `setInputFiles` with fixture paths (PDF, DOCX, and invalid cases: `.txt` as resume, oversize, corrupt) — assert the UI error banner text from the API error contract, and that no success state appears.
- **Downloads:** always `waitForEvent('download')` BEFORE clicking; assert suggested filename/format; verify contents outside the browser (page count == 1 via PyMuPDF — the browser proves the flow, Document Validation proves the artifact).
- **Screenshots:** `page.screenshot({ path, fullPage: true })` on failure and for visual spot-checks (mobile layout, preview rendering); keep them as test artifacts, not assertions (pixel-diff is brittle — assert structure/visibility instead).
- **Responsive/mobile:** run the journey in a mobile project (Pixel 5/7 context, touch); assert no horizontal overflow (`document.scrollingElement.scrollWidth <= innerWidth`), chat/upload reachable, tap targets usable.
- **Cross-browser:** chromium default; add firefox/webkit projects for the critical journey only (upload+generate+download) — full matrix on every PR is cost without signal.
- **Auth workflows:** v1 has no auth; when it lands, drive login via UI for one E2E and seed state via API/storage-state for the rest (never hardcode credentials in tests — env vars).
- **API through Playwright:** `request` fixture / `APIRequestContext` for setup and assertions (seed a project, assert endpoint contracts, check download-token expiry) — faster than UI-driving everything; keep at least one pure-UI journey golden.
- **Debugging:** `trace: 'on-first-retry'` + `page.pause()` locally (headed), HTML report (`npx playwright show-report`), console/network listeners attached in a fixture (`page.on('console'/'response')`) to surface failed API calls in the failure report.
- **CI/CD:** pinned browser builds (`playwright install --with-deps` in CI image/steps), sharding only when suite grows, artifacts (report/trace/screenshots) uploaded on failure, retries=1 in CI with trace-on-retry — a green-but-flaky suite is a failing suite.

## AI Resume Architect journey (acceptance scenarios)
1. Open app → dashboard/health visible. 2–3. Upload PDF resume, upload DOCX resume (separate projects). 4. Enter JD (paste + file). 5. Start Gemini chat (mocked backend in CI via fake/stream fixture where possible; live-key runs are manual gates, reported as such). 6. Request modification ("Emphasise Python") → proposal card appears. 7. Apply → preview updates. 8. Generate → validation state shown. 9. Download PDF + DOCX. 10. Verify both exactly one page + content matches (backend assertion step). 11. Invalid uploads rejected with safe errors. 12. Mobile project completes upload→chat→download without overflow.

## Common mistakes & troubleshooting
- `waitForTimeout`/sleeps and `div:nth-child` selectors → flake. Web-first assertions + semantic locators only.
- Clicking download without `waitForEvent('download')` registered first → missed event hangs.
- Asserting Gemini live text verbatim → brittle; assert structure (card appears, section named), mock the model in CI.
- Headed-only debugging that never runs headless → run the same spec headless before done.
- Browser can't reach dev server → check `baseURL`, CORS origin config, and whether the backend (not just Vite) is up; capture console/network in the report.
- MCP browser session looks stuck → check `opencode mcp list` / `/mcps`; the MCP server is a separate process from the test runner — restart that session, don't reinstall packages blindly.

## Quality checklist
- [ ] Journey spec passes headless on chromium + mobile project; firefox/webkit critical path green.
- [ ] Locators are role/label/test-id based; grep finds no `nth-child`/sleep hacks.
- [ ] Upload (valid PDF/DOCX + invalid), chat proposal, generate, and both downloads asserted; one-page verified on the downloaded bytes.
- [ ] Failure artifacts (trace/screenshot/report) produced and linked in the QA report.
- [ ] No real Gemini key or network dependency in CI specs (mocked), live checks labelled manual.
