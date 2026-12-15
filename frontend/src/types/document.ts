import type { Warning } from './api';

/** DocumentResponse — ARCHITECTURE.md §9.4. */
export interface Document {
  id: string;
  project_id: string;
  kind: 'resume' | 'jd';
  source_type: 'upload' | 'text';
  original_filename: string | null;
  media_type: string | null;
  extension: string | null;
  size_bytes: number | null;
  warnings: Warning[];
  created_at: string;
}

export type ResumeSourceFormat = 'pdf' | 'docx';
export type ResumeCreatedBy = 'upload' | 'edit_apply';

export interface PersonalInfo {
  full_name: string | null;
  email: string | null;
  phone: string | null;
  location: string | null;
  links: string[];
}

export interface SkillGroup {
  category: string | null;
  items: string[];
}

export interface EducationEntry {
  institution: string | null;
  degree: string | null;
  field: string | null;
  dates: string | null;
  description: string | null;
}

/** Shared shape for experience[] and internships[] (§9.4). */
export interface ExperienceEntry {
  job_title: string | null;
  company: string | null;
  dates: string | null;
  location: string | null;
  bullets: string[];
}

export interface ProjectEntry {
  name: string | null;
  description: string | null;
  technologies: string[];
  links: string[];
  bullets: string[];
}

export interface CertificationEntry {
  name: string;
  issuer: string | null;
  year_or_dates: string | null;
}

export interface AchievementEntry {
  title: string;
  description: string | null;
}

export interface PublicationEntry {
  title: string;
  venue: string | null;
  year_or_dates: string | null;
}

export type SectionType =
  | 'personal_info'
  | 'summary'
  | 'skills'
  | 'education'
  | 'experience'
  | 'internship'
  | 'projects'
  | 'certifications'
  | 'achievements'
  | 'publications'
  | 'other';

/**
 * Canonical ordered text block (§9.4). `section_id` is the stable target
 * that EditPlan edits refer to — internal layout metadata is stripped
 * from this public view by the backend.
 */
export interface ResumeSection {
  section_id: string;
  section_type: SectionType;
  heading: string | null;
  text: string;
}

/** ParsedResumeResponse (public view) — §9.4. */
export interface ParsedResume {
  id: string;
  project_id: string;
  source_document_id: string;
  source_format: ResumeSourceFormat;
  is_reconstructed: boolean;
  version_number: number;
  created_by: ResumeCreatedBy;
  personal_info: PersonalInfo;
  summary: string | null;
  skills: SkillGroup[];
  education: EducationEntry[];
  experience: ExperienceEntry[];
  internships: ExperienceEntry[];
  projects: ProjectEntry[];
  certifications: CertificationEntry[];
  achievements: AchievementEntry[];
  publications: PublicationEntry[];
  sections: ResumeSection[];
  warnings: Warning[];
  created_at: string;
}

/**
 * ResumeVersionSummary — backend deviation: GET …/resume/versions returns
 * these summaries, NOT full ParsedResume objects (full view is §9.2 #15).
 */
export interface ResumeVersionSummary {
  id: string;
  project_id: string;
  source_document_id: string;
  base_version_id: string | null;
  proposal_id: string | null;
  created_by: string;
  source_format: string;
  is_reconstructed: boolean;
  version_number: number;
  created_at: string;
}

/** ParsedJDResponse — §9.4 (`id` is the document id). */
export interface ParsedJD {
  id: string;
  project_id: string;
  title: string | null;
  raw_text: string;
  required_skills: string[];
  preferred_skills: string[];
  experience_requirements: string | null;
  responsibilities: string[];
  qualifications: string[];
  keywords: string[];
  warnings: Warning[];
  created_at: string;
}

/** POST …/documents/resume → 201 (§9.4). */
export interface ResumeUploadResponse {
  document: Document;
  resume: ParsedResume;
  warnings: Warning[];
}

/** POST …/documents/jd and POST …/jd/text → 201 (§9.4). */
export interface JDUploadResponse {
  document: Document;
  jd: ParsedJD;
  warnings: Warning[];
}

/** POST …/jd/text request (§9.4). */
export interface JdTextRequest {
  title?: string;
  raw_text: string;
}
