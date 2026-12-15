import type { Warning } from './api';
import type { ParsedResume } from './document';

/** MessageResponse — ARCHITECTURE.md §9.5. */
export type ProposalStatus = 'proposed' | 'applied' | 'rejected' | 'invalid';

export interface ChatMessage {
  id: string;
  project_id: string;
  role: 'user' | 'assistant';
  content: string;
  intent: string | null;
  proposal_id: string | null;
  proposal_status: ProposalStatus | null;
  base_resume_version_id: string | null;
  resulting_resume_version_id: string | null;
  created_at: string;
}

export type EditAction = 'replace' | 'append' | 'reorder_emphasis';

/** One edit inside an EditPlan (§9.5, §5.4). */
export interface EditPlanEdit {
  edit_id: string;
  section_id: string | null;
  section_type: string;
  action: EditAction;
  new_text: string;
  rationale: string;
  facts_used: string[];
}

/** The agent's only way to change the resume (§5.4). */
export type EditPlan = EditPlanEdit[];

export interface GuardrailIssue {
  code: string;
  message: string;
  edit_id: string | null;
  /** Additive backend field: position in the model's raw proposal. */
  edit_index: number | null;
}

export interface EditGuardrail {
  passed: boolean;
  issues: GuardrailIssue[];
}

/** EditProposalResponse — §9.5. Invalid proposals cannot be applied. */
export interface EditProposal {
  proposal_id: string;
  base_resume_version_id: string;
  status: ProposalStatus | string;
  summary: string;
  edits: EditPlanEdit[];
  guardrail: EditGuardrail;
  created_at: string;
}

export type ChatIntent =
  | 'answer'
  | 'edit_proposal'
  | 'clarification'
  | 'generate_request';

/**
 * ChatTurnResponse — §9.5 JSON mode and the SSE `done` payload.
 * Backend deviation (verified in backend/models/schemas.py): there is
 * NO top-level `intent` on the turn — the intent lives on
 * `assistant_message.intent`. Read it from there.
 */
export interface ChatTurn {
  user_message: ChatMessage;
  assistant_message: ChatMessage;
  proposal: EditProposal | null;
}

/**
 * EditProposalDetailEdit — additive GET …/chat/edit-plans/{proposal_id}
 * (Task 10.1). `section` is the stored Task 06 key; `section_id` mirrors
 * it. `action` is the wire form (`reorder_emphasis`).
 */
export interface EditProposalDetailEdit {
  edit_id: string;
  section: string | null;
  section_id: string | null;
  section_type: string;
  action: string;
  new_text: string;
  rationale: string;
  facts_used: string[];
}

/**
 * EditProposalDetailResponse — GET …/chat/edit-plans/{proposal_id}
 * (Task 10.1, additive beyond locked §9). Used to re-render historical
 * proposal cards after a page refresh.
 */
export interface EditProposalDetail {
  proposal_id: string;
  status: string;
  base_resume_version_id: string | null;
  resulting_resume_version_id: string | null;
  intent: string | null;
  edits: EditProposalDetailEdit[];
  guardrail: EditGuardrail;
  created_at: string;
}

/** POST …/chat/messages request (§9.5). `client_message_id` is idempotency. */
export interface ChatMessageRequest {
  content: string;
  client_message_id?: string;
}

/** POST …/chat/edit-plans/{proposal_id}/apply → 201 (§9.5). */
export interface ApplyProposalRequest {
  edit_ids?: string[];
}

/** Per-edit outcome (additive backend detail on the apply response). */
export interface ApplyEditResult {
  edit_id: string;
  applied: boolean;
  code: string | null;
  reason: string | null;
  section_id: string | null;
  section_type: string | null;
  action: string | null;
}

/**
 * Apply outcome. Backend deviation: a zero-applied apply returns **200**
 * with `new_resume_version: null` (no version created, proposal stays
 * proposed) — the UI must handle the null case and show skip reasons
 * from `edit_results`. ≥1 applied → 201 with the new version.
 */
export interface ApplyProposalResponse {
  new_resume_version: ParsedResume | null;
  applied_edit_ids: string[];
  skipped_edit_ids: string[];
  edit_results: ApplyEditResult[];
  warnings: Warning[];
}

/** POST …/chat/edit-plans/{proposal_id}/reject → 200 (§9.5). */
export interface RejectProposalResponse {
  proposal_id: string;
  status: string;
}

/** SSE events for POST …/chat/messages?stream=true (§9.5). */
export type ChatStreamEvent =
  | { type: 'token'; delta: string }
  | { type: 'done'; turn: ChatTurn };
