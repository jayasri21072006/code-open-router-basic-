---
name: react-typescript
description: Use when building or reviewing the React + TypeScript + Tailwind frontend — workspace UI, chat interface, uploads, previews, downloads, and responsive layout.
---

# React + TypeScript — AI Resume Architect Frontend

## When to use
Any work in `frontend/src/`: pages, components, API client, types, styling.

## Architecture
- Vite + React + TypeScript, Tailwind CSS. Pages: `Dashboard`, `Workspace`. Components grouped by feature area, not by widget type: chat (`ChatPanel`, `EditProposalCard`), documents (`UploadDropzone`, `PreviewPane`, `DownloadBar`), analysis (`AnalysisPanel`, `JdPanel`).
- `src/services/api.ts` is the ONLY place that knows URLs, headers, and SSE parsing. Components call typed functions (`api.uploadResume(projectId, file)`, `api.streamChat(...)`); they never call `fetch` ad hoc.
- `src/types/` mirrors backend Pydantic schemas (`ParsedResume`, `AnalysisReport`, `EditPlan`, …). When a backend schema changes, update types + api client together — the OpenAPI schema is the contract.

## Component design
- Small, presentational components receiving props; container components own fetching/state. A component that both fetches and formats a whole page is a smell — split it.
- Every async surface needs four states rendered: loading (skeleton/spinner), empty, error (with retry where sensible), success. No blank panels, no infinite spinners.
- No fake buttons (AGENTS.md §14.12): every control calls a real endpoint or it does not ship. Disabled states must explain why (e.g. "Add a job description to run matching").

## State management
- Server state lives in the API layer (fetch on demand, invalidate after mutations like upload/edit/generate). Keep it simple: local `useState`/`useReducer` per workspace; lift state only to the Workspace page that coordinates panels.
- Chat state: append-only message list + streaming buffer for the in-flight reply; proposed edits are data (`EditPlan` cards with Apply/Reject), not text parsed later.
- Do not duplicate backend truth client-side: no recomputed compatibility scores, no client-side page counting. Display what the API returned, including "unverified" labels.

## Chat + streaming UX
- Consume the SSE stream from `POST /api/v1/chat`: render tokens incrementally, then render `EditPlan` cards when the final structured payload arrives. Handle stream errors by keeping the partial reply visible with a retry action.
- Preserve conversation history from the API on load (survives refresh — memory is server-side).

## Styling and responsiveness
- Tailwind utility-first; define theme tokens (colours, spacing, fonts) in config rather than ad-hoc hex values sprinkled through components.
- Desktop: multi-panel workspace (preview | JD/analysis | chat). Mobile: single column with panels stacked/tabbed, chat reachable without horizontal scrolling. Test at ~375px and desktop widths before calling a screen done.
- Professional, calm Claude-like aesthetic (AGENTS.md §8): whitespace, restrained colour, no clutter, accessible contrast and focus states, labelled inputs.

## Document preview & downloads
- Preview shows the SAME validated PDF artifact the user downloads (serve generated PDF inline; browser PDF viewer or react-pdf). Never render a look-alike HTML preview that can diverge from the download.
- Downloads go through backend endpoints (project/version/format); surface validation state ("One-page verified" vs "Page count unverified") exactly as the API reports it.

## Common mistakes to avoid
- `any` types or untyped API responses that silently drift from backend schemas.
- Business rules in components (skill matching, overflow logic, fact checks).
- API keys, Gemini calls, or secrets anywhere in frontend code/bundles.
- Global state libraries added for state that is really just server data + local UI state.
- Desktop-only layouts that break the mobile journey.

## Quality checklist
- [ ] Every button/control hits a real endpoint; loading/empty/error states exist per panel.
- [ ] Types match backend schemas; `tsc` clean, no `any` leaks at the API boundary.
- [ ] Chat streams, renders EditPlan cards, and survives page refresh (history from API).
- [ ] Preview == download artifact; validation labels match API truth.
- [ ] Journey works at mobile width; focus/contrast basics checked.
