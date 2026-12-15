import { useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { api } from '../services/api';
import { errorCode, humaniseIntent } from '../lib/format';
import { friendlyError, friendlyErrorText } from '../utils/userErrors';
import type { FriendlyError } from '../utils/userErrors';
import type {
  ApplyEditResult,
  ChatMessage,
  EditPlanEdit,
  EditProposal,
  EditProposalDetail,
} from '../types';
import EditProposalCard from './EditProposalCard';
import ErrorBanner from './ErrorBanner';

interface ChatPanelProps {
  projectId: string;
  hasResume: boolean;
  /** Current resume version id — proposed cards are applyable only when
   *  their base version is still current (else the backend 409s STALE). */
  currentResumeVersionId: string | null;
  geminiConfigured: boolean | null;
  /** Workspace refresh after an applied edit / stale-proposal conflict. */
  onResumeChanged: () => Promise<void>;
  /** Highlights the generation panel when the agent intent is generate_request. */
  onGenerateIntent: () => void;
  /** Shows an applied proposal's resulting version in the Versions panel. */
  onViewVersion: (versionId: string) => void;
  notifyToast: (message: string) => void;
}

/** Normalise the Task 10.1 detail shape onto the card's EditProposal shape. */
function detailToProposal(detail: EditProposalDetail): EditProposal {
  const knownActions: EditPlanEdit['action'][] = ['replace', 'append', 'reorder_emphasis'];
  return {
    proposal_id: detail.proposal_id,
    base_resume_version_id: detail.base_resume_version_id ?? '',
    status: detail.status,
    summary: '',
    edits: detail.edits.map((edit) => ({
      edit_id: edit.edit_id,
      section_id: edit.section_id ?? edit.section,
      section_type: edit.section_type,
      action: (knownActions.includes(edit.action as EditPlanEdit['action'])
        ? edit.action
        : 'replace') as EditPlanEdit['action'],
      new_text: edit.new_text,
      rationale: edit.rationale,
      facts_used: edit.facts_used,
    })),
    guardrail: detail.guardrail,
    created_at: detail.created_at,
  };
}

interface FailedSend {
  content: string;
  clientMessageId: string;
}

/** Example prompts (AGENTS.md §4) — clicking fills the composer only. */
const SUGGESTION_CHIPS = [
  'Tailor my resume for this Machine Learning Engineer position.',
  'Give more importance to Python, SQL, Machine Learning and Generative AI.',
  'Improve my project descriptions.',
  'Generate the final resume.',
];

/**
 * AI chat panel (§9.5): server-side history, SSE streaming turn with an
 * elapsed-seconds timer (live Gemini replies can take over a minute —
 * there is deliberately NO client timeout under 3 minutes), authoritative
 * `done` payload, and reviewable edit-proposal cards.
 *
 * Historical proposal cards are re-rendered after a refresh from the
 * Task 10.1 GET …/chat/edit-plans/{proposal_id} detail endpoint; a
 * per-card fetch failure shows a note + retry without breaking history.
 */
export default function ChatPanel({
  projectId,
  hasResume,
  currentResumeVersionId,
  geminiConfigured,
  onResumeChanged,
  onGenerateIntent,
  onViewVersion,
  notifyToast,
}: ChatPanelProps) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [proposals, setProposals] = useState<Record<string, EditProposal>>({});
  const [proposalDetailErrors, setProposalDetailErrors] = useState<Record<string, string>>({});
  const [proposalDetailLoading, setProposalDetailLoading] = useState<Record<string, boolean>>({});
  const [resultingVersionByProposal, setResultingVersionByProposal] = useState<
    Record<string, string>
  >({});
  const [applyResults, setApplyResults] = useState<Record<string, ApplyEditResult[]>>({});
  const [loadingHistory, setLoadingHistory] = useState(true);
  const [historyError, setHistoryError] = useState<FriendlyError | null>(null);
  const [reloadNonce, setReloadNonce] = useState(0);
  const [draft, setDraft] = useState('');
  const [sending, setSending] = useState(false);
  const [elapsedSeconds, setElapsedSeconds] = useState(0);
  const [streamBuffer, setStreamBuffer] = useState('');
  const [sendError, setSendError] = useState<FriendlyError | null>(null);
  const [lastFailed, setLastFailed] = useState<FailedSend | null>(null);
  const [staleBanner, setStaleBanner] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busyProposalId, setBusyProposalId] = useState<string | null>(null);
  const sendStartedAtRef = useRef<number | null>(null);
  const scrollRef = useRef<HTMLDivElement | null>(null);

  // ---- historical proposal details (per-card, non-breaking) ----------
  async function fetchProposalDetail(proposalId: string, signal?: AbortSignal): Promise<void> {
    setProposalDetailLoading((prev) => ({ ...prev, [proposalId]: true }));
    try {
      const detail = await api.getEditProposal(projectId, proposalId, signal);
      setProposals((prev) => ({ ...prev, [proposalId]: detailToProposal(detail) }));
      if (detail.resulting_resume_version_id) {
        setResultingVersionByProposal((prev) => ({
          ...prev,
          [proposalId]: detail.resulting_resume_version_id as string,
        }));
      }
      setProposalDetailErrors((prev) => {
        const next = { ...prev };
        delete next[proposalId];
        return next;
      });
    } catch (cause) {
      if (cause instanceof DOMException && cause.name === 'AbortError') return;
      setProposalDetailErrors((prev) => ({
        ...prev,
        [proposalId]: friendlyError(cause, 'Could not load this proposal’s details.').message,
      }));
    } finally {
      if (!signal?.aborted) {
        setProposalDetailLoading((prev) => ({ ...prev, [proposalId]: false }));
      }
    }
  }

  // ---- history -------------------------------------------------------
  useEffect(() => {
    const controller = new AbortController();
    setLoadingHistory(true);
    setHistoryError(null);
    (async () => {
      const firstPage = await api.getChatHistory(projectId, {
        limit: 100,
        offset: 0,
        signal: controller.signal,
      });
      if (firstPage.total <= firstPage.items.length) return firstPage.items;
      // Keep the most recent page (oldest→newest within the page, §9.5).
      const lastPage = await api.getChatHistory(projectId, {
        limit: 100,
        offset: firstPage.total - 100,
        signal: controller.signal,
      });
      return lastPage.items;
    })()
      .then((items) => {
        setMessages(items);
        const proposalIds = [
          ...new Set(
            items
              .map((m) => m.proposal_id)
              .filter((id): id is string => id !== null),
          ),
        ];
        proposalIds.forEach((proposalId) => {
          void fetchProposalDetail(proposalId, controller.signal);
        });
      })
      .catch((cause: unknown) => {
        if (cause instanceof DOMException && cause.name === 'AbortError') return;
        setHistoryError(friendlyError(cause, 'Could not load the conversation history.'));
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoadingHistory(false);
      });
    return () => controller.abort();
  }, [projectId, reloadNonce]);

  // ---- elapsed timer while waiting for the (slow) live reply ---------
  useEffect(() => {
    if (!sending) return;
    const timer = window.setInterval(() => {
      if (sendStartedAtRef.current !== null) {
        setElapsedSeconds(Math.floor((Date.now() - sendStartedAtRef.current) / 1000));
      }
    }, 1000);
    return () => window.clearInterval(timer);
  }, [sending]);

  // ---- keep the newest message in view --------------------------------
  useEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages, streamBuffer, sending]);

  async function sendMessage(content: string, clientMessageId: string): Promise<void> {
    if (sending) return;
    setSending(true);
    setSendError(null);
    setNotice(null);
    setStaleBanner(null);
    setStreamBuffer('');
    setElapsedSeconds(0);
    sendStartedAtRef.current = Date.now();
    try {
      const turn = await api.streamChatMessage(
        projectId,
        { content, client_message_id: clientMessageId },
        { onToken: (delta) => setStreamBuffer((prev) => prev + delta) },
      );
      // The `done` payload is authoritative — replace any streamed text.
      setStreamBuffer('');
      setMessages((prev) => {
        const seen = new Set(prev.map((m) => m.id));
        const additions = [turn.user_message, turn.assistant_message].filter(
          (m) => !seen.has(m.id),
        );
        return additions.length > 0 ? [...prev, ...additions] : prev;
      });
      if (turn.proposal) {
        setProposals((prev) => ({ ...prev, [turn.proposal!.proposal_id]: turn.proposal! }));
      }
      if (turn.assistant_message.intent === 'generate_request') {
        onGenerateIntent();
      }
      setLastFailed(null);
      setDraft('');
    } catch (cause) {
      // Partial streamed text stays visible above; retry reuses the same
      // client_message_id so a persisted turn is replayed, never doubled.
      setSendError(friendlyError(cause, 'The assistant could not reply.'));
      setLastFailed({ content, clientMessageId });
    } finally {
      setSending(false);
      sendStartedAtRef.current = null;
    }
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>): void {
    event.preventDefault();
    const content = draft.trim();
    if (!content || sending || !hasResume || geminiConfigured === false) return;
    void sendMessage(content, globalThis.crypto.randomUUID());
  }

  // ---- proposal apply / reject ----------------------------------------
  function markProposalStatus(proposalId: string, status: string): void {
    setProposals((prev) =>
      prev[proposalId] ? { ...prev, [proposalId]: { ...prev[proposalId], status } } : prev,
    );
    setMessages((prev) =>
      prev.map((m) =>
        m.proposal_id === proposalId
          ? { ...m, proposal_status: status as ChatMessage['proposal_status'] }
          : m,
      ),
    );
  }

  async function handleApply(proposalId: string, editIds: string[]): Promise<void> {
    if (busyProposalId) return;
    setBusyProposalId(proposalId);
    setSendError(null);
    setNotice(null);
    setStaleBanner(null);
    try {
      const result = await api.applyEditProposal(projectId, proposalId, {
        edit_ids: editIds,
      });
      setApplyResults((prev) => ({ ...prev, [proposalId]: result.edit_results }));
      if (result.new_resume_version) {
        setResultingVersionByProposal((prev) => ({
          ...prev,
          [proposalId]: result.new_resume_version!.id,
        }));
        markProposalStatus(proposalId, 'applied');
        await onResumeChanged();
        notifyToast(
          `Applied ${result.applied_edit_ids.length} edit(s) — a new resume version (v${result.new_resume_version.version_number}) is now current.`,
        );
      } else {
        // 200 zero-applied (backend deviation): no version was created and
        // the proposal stays open — the card lists each skip reason.
        setNotice(
          'No edits were applied and no new version was created. See the per-edit skip reasons on the proposal card — you can adjust the selection and try again, or reject it.',
        );
      }
    } catch (cause) {
      if (errorCode(cause) === 'STALE_RESUME_VERSION') {
        setStaleBanner(
          `${friendlyErrorText(cause, 'Your resume changed since this suggestion was created. Review the latest version.')} Ask the assistant again for a fresh proposal against the latest version.`,
        );
        await onResumeChanged();
      } else {
        setSendError(friendlyError(cause, 'Could not apply the proposal.'));
        if (errorCode(cause) === 'PROPOSAL_NOT_APPLICABLE') {
          setReloadNonce((n) => n + 1);
        }
      }
    } finally {
      setBusyProposalId(null);
    }
  }

  async function handleReject(proposalId: string): Promise<void> {
    if (busyProposalId) return;
    setBusyProposalId(proposalId);
    setSendError(null);
    try {
      await api.rejectEditProposal(projectId, proposalId);
      markProposalStatus(proposalId, 'rejected');
      notifyToast('Proposal rejected — your resume was left unchanged.');
    } catch (cause) {
      setSendError(friendlyError(cause, 'Could not reject the proposal.'));
      if (errorCode(cause) === 'PROPOSAL_NOT_APPLICABLE') {
        setReloadNonce((n) => n + 1);
      }
    } finally {
      setBusyProposalId(null);
    }
  }

  const composerReason = !hasResume
    ? 'Chat needs a resume first — upload one in the Resume panel (the backend returns 409 RESUME_REQUIRED otherwise).'
    : geminiConfigured === false
      ? 'Gemini is not configured on the backend (health: gemini_configured=false), so chat is unavailable.'
      : null;

  return (
    <div className="space-y-3">
      <ErrorBanner
        message={historyError?.message ?? null}
        code={historyError?.code}
        onRetry={() => setReloadNonce((n) => n + 1)}
        retryLabel="Retry loading history"
      />
      {staleBanner ? (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900"
        >
          <p className="min-w-0">{staleBanner}</p>
          <button
            type="button"
            onClick={() => {
              void onResumeChanged();
              document
                .getElementById('resume-panel')
                ?.scrollIntoView({ behavior: 'smooth', block: 'start' });
            }}
            className="shrink-0 rounded-lg border border-amber-200 bg-white px-3 py-1.5 text-sm font-medium text-amber-900 transition hover:border-amber-400"
          >
            Review latest resume
          </button>
        </div>
      ) : null}
      {notice ? (
        <p role="status" className="rounded-xl bg-paper px-3 py-2 text-sm text-muted">
          {notice}
        </p>
      ) : null}

      <div
        ref={scrollRef}
        className="max-h-[28rem] space-y-3 overflow-y-auto pr-1"
        aria-label="Conversation history"
      >
        {loadingHistory ? (
          <p className="animate-pulse text-sm text-muted">Loading conversation…</p>
        ) : messages.length === 0 && !sending ? (
          <div className="rounded-2xl border border-dashed border-line bg-paper px-3 py-5 text-center">
            <p className="text-sm text-muted">
              No messages yet. Try: “Tailor my resume for this role — emphasise the relevant
              projects.”
            </p>
            <div className="mt-3 flex flex-wrap justify-center gap-1.5">
              {SUGGESTION_CHIPS.map((suggestion) => (
                <button
                  key={suggestion}
                  type="button"
                  disabled={!hasResume || geminiConfigured === false || sending}
                  onClick={() => setDraft(suggestion)}
                  className="min-h-10 rounded-full border border-line bg-white px-3 py-1.5 text-xs font-medium text-ink shadow-sm transition hover:-translate-y-px hover:border-accent hover:text-accent hover:shadow-card disabled:opacity-50"
                >
                  {suggestion}
                </button>
              ))}
            </div>
            <p className="mt-2 text-[11px] text-muted">
              Tap a suggestion to fill the composer, then press Send.
            </p>
          </div>
        ) : null}

        {messages.map((message) => {
          const proposalId = message.proposal_id;
          const proposal = proposalId !== null ? proposals[proposalId] : undefined;
          const detailError = proposalId !== null ? proposalDetailErrors[proposalId] : undefined;
          const detailLoading =
            proposalId !== null ? (proposalDetailLoading[proposalId] ?? false) : false;
          const applyEnabled =
            proposal !== undefined &&
            proposal.status === 'proposed' &&
            currentResumeVersionId !== null &&
            proposal.base_resume_version_id === currentResumeVersionId;
          const resultingVersionId =
            proposalId !== null
              ? (resultingVersionByProposal[proposalId] ??
                message.resulting_resume_version_id ??
                null)
              : null;
          const intentLabel = humaniseIntent(message.intent);
          return (
            <div key={message.id} className="space-y-2">
              <div
                className={
                  message.role === 'user'
                    ? 'ml-auto w-fit max-w-[92%] rounded-2xl rounded-br-sm bg-accent px-3 py-2 text-sm leading-relaxed text-white'
                    : 'mr-auto w-fit max-w-[92%] rounded-2xl rounded-bl-sm border border-line bg-paper px-3 py-2 text-sm leading-relaxed text-ink'
                }
              >
                <p className="whitespace-pre-line">{message.content}</p>
                {intentLabel || message.proposal_status ? (
                  <p
                    className={`mt-1 text-xs ${message.role === 'user' ? 'text-orange-100' : 'text-muted'}`}
                  >
                    {intentLabel ? `${intentLabel} · ` : ''}
                    {message.proposal_status
                      ? `proposal ${message.proposal_status}`
                      : ''}
                  </p>
                ) : null}
              </div>
              {proposal ? (
                <EditProposalCard
                  proposal={proposal}
                  busy={busyProposalId === proposal.proposal_id}
                  applyResults={applyResults[proposal.proposal_id] ?? null}
                  applyEnabled={applyEnabled}
                  resultingVersionId={resultingVersionId}
                  onViewResultingVersion={onViewVersion}
                  onApply={(id, editIds) => void handleApply(id, editIds)}
                  onReject={(id) => void handleReject(id)}
                />
              ) : proposalId ? (
                detailError ? (
                  <div className="flex flex-wrap items-center gap-2 text-xs leading-relaxed text-muted">
                    <span>
                      Couldn&apos;t load this proposal&apos;s details ({detailError}). The
                      conversation itself is unaffected.
                    </span>
                    <button
                      type="button"
                      disabled={detailLoading}
                      onClick={() => void fetchProposalDetail(proposalId)}
                      className="rounded-lg border border-line bg-white px-2.5 py-1 font-medium text-ink transition hover:border-accent hover:text-accent disabled:opacity-50"
                    >
                      {detailLoading ? 'Retrying…' : 'Retry proposal'}
                    </button>
                  </div>
                ) : (
                  <p className="animate-pulse text-xs text-muted">Loading proposal…</p>
                )
              ) : null}
            </div>
          );
        })}

        {sending ? (
          <div className="mr-auto w-fit max-w-[92%] rounded-2xl rounded-bl-sm border border-line bg-paper px-3 py-2 text-sm leading-relaxed text-ink">
            {streamBuffer ? (
              <p className="whitespace-pre-line">
                {streamBuffer}
                <span
                  aria-hidden="true"
                  className="caret-blink ml-1 inline-block h-4 w-0.5 translate-y-0.5 bg-accent"
                />
              </p>
            ) : (
              <p className="flex items-center gap-2 text-muted" role="status">
                <span
                  className="h-4 w-4 animate-spin rounded-full border-2 border-line border-t-accent"
                  aria-hidden="true"
                />
                <span>
                  AI is thinking
                  <span aria-hidden="true" className="inline-flex gap-0.5 pl-1">
                    <span className="h-1 w-1 animate-bounce rounded-full bg-muted [animation-delay:0ms]" />
                    <span className="h-1 w-1 animate-bounce rounded-full bg-muted [animation-delay:150ms]" />
                    <span className="h-1 w-1 animate-bounce rounded-full bg-muted [animation-delay:300ms]" />
                  </span>
                </span>
                <span className="tabular-nums">· {elapsedSeconds}s elapsed</span>
              </p>
            )}
            <div
              className="mt-2 h-1 overflow-hidden rounded-full bg-line"
              role="progressbar"
              aria-label="Assistant reply in progress"
            >
              <div className="shimmer h-full w-1/3 rounded-full bg-gradient-to-r from-indigo-500 to-violet-500" />
            </div>
            <p className="mt-1.5 text-xs text-muted">
              Live replies can take a minute or two — keep this tab open, this will not time out
              quickly.
            </p>
          </div>
        ) : null}
      </div>

      <ErrorBanner
        message={sendError?.message ?? null}
        code={sendError?.code}
        onRetry={
          lastFailed
            ? () => void sendMessage(lastFailed.content, lastFailed.clientMessageId)
            : undefined
        }
        retryLabel="Retry send"
      />

      <form onSubmit={handleSubmit} className="space-y-2">
        <label htmlFor="chat-input" className="block text-sm font-medium text-ink">
          Message the assistant
        </label>
        <div className="flex items-start gap-2">
          <textarea
            id="chat-input"
            rows={2}
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            disabled={!hasResume || geminiConfigured === false || sending}
            maxLength={8000}
            placeholder="e.g. Give more importance to Python, SQL and the ML projects"
            aria-describedby={composerReason ? 'chat-composer-reason' : undefined}
            className="min-w-0 flex-1 rounded-xl border border-line bg-paper px-3 py-2 text-sm text-ink placeholder:text-muted disabled:cursor-not-allowed disabled:opacity-60"
          />
          <button
            type="submit"
            disabled={
              !hasResume ||
              geminiConfigured === false ||
              sending ||
              draft.trim().length === 0
            }
            className="min-h-10 shrink-0 rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 px-4 py-2 text-sm font-medium text-white shadow-sm transition hover:-translate-y-px hover:shadow-lift disabled:cursor-not-allowed disabled:opacity-50"
          >
            {sending ? 'Sending…' : 'Send'}
          </button>
        </div>
        {composerReason ? (
          <p id="chat-composer-reason" className="text-sm leading-relaxed text-muted">
            {composerReason}
          </p>
        ) : null}
      </form>
    </div>
  );
}
