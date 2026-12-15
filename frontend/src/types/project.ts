/** ProjectResponse — ARCHITECTURE.md §9.3. `user_id` is always null in v1. */
export interface Project {
  id: string;
  title: string;
  user_id: string | null;
  active_resume_document_id: string | null;
  active_jd_document_id: string | null;
  current_resume_version_id: string | null;
  created_at: string;
  updated_at: string;
}

/** POST /projects and PATCH /projects/{id} request body (§9.3). */
export interface CreateProjectRequest {
  title?: string;
}

export type UpdateProjectRequest = CreateProjectRequest;
