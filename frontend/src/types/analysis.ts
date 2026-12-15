/**
 * AnalysisReportResponse — ARCHITECTURE.md §9.4 as implemented by the
 * backend. Deviations from the §9.4 diagram (verified in
 * backend/models/schemas.py):
 * - `matched_skills` / `missing_skills` are OBJECTS ({skill, requirement,
 *   sections, evidence}), not plain strings; additive string views
 *   (matched_required_skills, …) are also present.
 * - `relevant_project_details` / `relevant_experience_details` are
 *   free-form dicts; `relevant_projects` / `relevant_experience` are the
 *   string views to display.
 * - `is_official_ats_score` is a plain bool (always false).
 * The compatibility score is a transparent backend heuristic; it is
 * never recomputed client-side and never labelled an official ATS score.
 */

export type ScoreComponent =
  | 'required_skills'
  | 'preferred_skills'
  | 'keywords'
  | 'experience_signal';

export interface ScoreBreakdownEntry {
  component: ScoreComponent;
  points: number;
  max_points: number;
  explanation: string;
}

/** Backend MatchedSkill object: evidence phrases quote the resume text. */
export interface MatchedSkill {
  skill: string;
  requirement: string;
  sections: string[];
  evidence: string[];
}

export interface MissingSkill {
  skill: string;
  requirement: string;
}

export interface AnalysisSuggestion {
  category: string;
  message: string;
  related_skills: string[];
}

export interface AnalysisReport {
  id: string;
  project_id: string;
  resume_version_id: string;
  jd_document_id: string;
  compatibility_score: number;
  score_breakdown: ScoreBreakdownEntry[];
  matched_skills: MatchedSkill[];
  missing_skills: MissingSkill[];
  matched_required_skills: string[];
  matched_preferred_skills: string[];
  missing_required_skills: string[];
  missing_preferred_skills: string[];
  relevant_projects: string[];
  relevant_project_details: Record<string, unknown>[];
  relevant_experience: string[];
  relevant_experience_details: Record<string, unknown>[];
  suggestions: AnalysisSuggestion[];
  /** Always false — the score is our heuristic, not an official ATS score. */
  is_official_ats_score: boolean;
  created_at: string;
}

/** POST …/analysis request (§9.4). Omit to use the active JD. */
export interface RunAnalysisRequest {
  jd_document_id?: string;
}
