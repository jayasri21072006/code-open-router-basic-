import { useState } from 'react';
import { humaniseAction } from '../lib/format';
import type { ApplyEditResult, EditProposal } from '../types';

interface EditProposalCardProps {
  proposal: EditProposal;
  busy: boolean;
  applyResults: ApplyEditResult[] | null;
  /** False when a proposed card's base version is no longer current:
   *  Apply is disabled (the backend would 409 STALE_RESUME_VERSION). */
  applyEnabled?: boolean;
  /** For applied proposals: the version the edits produced, if known. */
  resultingVersionId?: string | null;
  onViewResultingVersion?: (versionId: string) => void;
  onApply: (proposalId: string, editIds: string[]) => void;
  onReject: (proposalId: string) => void;
}

/**
 * Reviewable proposed-edit card (§9.5). Guardrail-failed edits are shown
 * unchecked + disabled with the reason; the user picks which remaining
 * edits to apply. Guardrail issues for edits that never entered the
 * proposal (edit_index, edit_id null) are listed separately.
 */
export default function EditProposalCard({
  proposal,
  busy,
  applyResults,
  applyEnabled = true,
  resultingVersionId = null,
  onViewResultingVersion,
  onApply,
  onReject,
}: EditProposalCardProps) {
  const failedEditIds = new Set(
    proposal.guardrail.issues
      .map((issue) => issue.edit_id)
      .filter((id): id is string => id !== null),
  );
  const [selected, setSelected] = useState<Set<string>>(
    () =>
      new Set(
        proposal.edits.filter((edit) => !failedEditIds.has(edit.edit_id)).map((e) => e.edit_id),
      ),
  );
  const actionable = proposal.status === 'proposed';
  const canApply = actionable && applyEnabled;
  const statusLabel =
    proposal.status === 'applied'
      ? 'Applied'
      : proposal.status === 'rejected'
        ? 'Rejected'
        : proposal.status === 'invalid'
          ? 'Invalid — cannot be applied'
          : 'Proposal — review before applying';

  function toggle(editId: string): void {
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(editId)) next.delete(editId);
      else next.add(editId);
      return next;
    });
  }

  return (
    <div
      className={`rounded-xl border px-3 py-3 ${
        proposal.status === 'applied'
          ? 'panel-enter border-emerald-200 bg-emerald-50/60'
          : 'border-line bg-paper'
      }`}
    >
      <p className="text-sm font-semibold text-ink">Proposed edits</p>
      <p className="text-xs text-muted">
        {statusLabel}
        {proposal.summary ? ` · ${proposal.summary}` : ''}
      </p>

      {proposal.status === 'applied' ? (
        <p className="mt-1.5 flex flex-wrap items-center gap-2 text-xs leading-relaxed text-muted">
          <span>These edits were applied to your resume.</span>
          {resultingVersionId && onViewResultingVersion ? (
            <button
              type="button"
              onClick={() => onViewResultingVersion(resultingVersionId)}
              className="rounded-lg border border-line bg-white px-2.5 py-1 font-medium text-ink transition hover:border-accent hover:text-accent"
            >
              View resulting version
            </button>
          ) : null}
        </p>
      ) : proposal.status === 'rejected' ? (
        <p className="mt-1.5 text-xs leading-relaxed text-muted">
          Rejected — this proposal was discarded and your resume was not changed by it.
        </p>
      ) : proposal.status === 'invalid' ? (
        <p className="mt-1.5 text-xs leading-relaxed text-muted">
          Invalid — the guardrail blocked every edit in this proposal, so it can never be applied.
        </p>
      ) : actionable && !applyEnabled ? (
        <p className="mt-1.5 text-xs leading-relaxed text-amber-900">
          Your resume has changed since this proposal was made (its base version is no longer
          current), so it can&apos;t be applied now. Reject it, or ask the assistant for a fresh
          proposal against the latest version.
        </p>
      ) : null}

      {proposal.guardrail.issues.length > 0 ? (
        <div className="mt-2 space-y-1" aria-label="Guardrail rejected items">
          {proposal.guardrail.issues.map((issue, index) => (
            <p key={index} className="text-xs leading-relaxed text-red-800">
              <span className="font-mono font-semibold">{issue.code}</span>
              {issue.edit_index !== null ? ` (raw item ${issue.edit_index + 1})` : ''}:{' '}
              {issue.message}
            </p>
          ))}
          <p className="text-xs text-muted">
            Rejected items above were not included in this proposal — nothing was silently changed.
          </p>
        </div>
      ) : null}

      <ul className="mt-3 space-y-3">
        {proposal.edits.map((edit) => {
          const failed = failedEditIds.has(edit.edit_id);
          return (
            <li key={edit.edit_id} className="rounded-lg bg-white px-3 py-2 ring-1 ring-line">
              <label
                className={`flex items-start gap-2 text-sm ${failed || !canApply ? 'opacity-60' : ''}`}
              >
                <input
                  type="checkbox"
                  checked={failed ? false : selected.has(edit.edit_id)}
                  disabled={failed || !canApply || busy}
                  onChange={() => toggle(edit.edit_id)}
                  className="mt-0.5 h-4 w-4 shrink-0 accent-accent"
                  aria-label={`Apply edit for ${edit.section_type || 'section'}`}
                />
                <span className="min-w-0">
                  <span className="font-medium text-ink">
                    {humaniseAction(edit.action)} · {edit.section_type || 'section'}
                    {edit.section_id ? ` (${edit.section_id})` : ''}
                  </span>
                  {failed ? (
                    <span className="block text-xs text-red-700">
                      Blocked by the factual guardrail — not selectable.
                    </span>
                  ) : null}
                  <span className="mt-1 block whitespace-pre-line leading-relaxed text-muted">
                    {edit.new_text}
                  </span>
                  {edit.rationale ? (
                    <span className="mt-1 block text-xs leading-relaxed text-muted">
                      Why: {edit.rationale}
                    </span>
                  ) : null}
                  {edit.facts_used.length > 0 ? (
                    <span className="mt-0.5 block text-xs text-muted">
                      Based on: {edit.facts_used.join(' · ')}
                    </span>
                  ) : null}
                </span>
              </label>
            </li>
          );
        })}
      </ul>

      {applyResults && applyResults.length > 0 ? (
        <ul className="mt-3 space-y-1" aria-label="Apply results">
          {applyResults.map((result, index) => (
            <li key={`${result.edit_id}-${index}`} className="text-xs text-muted">
              <span className={result.applied ? 'font-medium text-emerald-800' : 'font-medium text-red-800'}>
                {result.applied ? 'Applied' : 'Skipped'}
              </span>{' '}
              {result.edit_id}
              {result.code ? <span className="font-mono"> [{result.code}]</span> : null}
              {result.reason ? ` — ${result.reason}` : ''}
            </li>
          ))}
        </ul>
      ) : null}

      {actionable ? (
        <div className="mt-3 flex flex-wrap gap-2">
          <button
            type="button"
            disabled={busy || !applyEnabled || selected.size === 0}
            onClick={() => onApply(proposal.proposal_id, [...selected])}
            className="min-h-10 rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 px-4 py-2 text-sm font-medium text-white shadow-sm transition hover:-translate-y-px hover:shadow-lift disabled:cursor-not-allowed disabled:opacity-50"
          >
            {busy ? 'Applying…' : `Apply ${selected.size} edit${selected.size === 1 ? '' : 's'}`}
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => onReject(proposal.proposal_id)}
            className="rounded-xl border border-line bg-white px-4 py-2 text-sm font-medium text-ink transition hover:border-red-300 hover:text-red-700 disabled:cursor-not-allowed disabled:opacity-50"
          >
            Reject proposal
          </button>
        </div>
      ) : null}
    </div>
  );
}
