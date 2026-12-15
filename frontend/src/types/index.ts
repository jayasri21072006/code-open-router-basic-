/**
 * TypeScript mirrors of the locked §9 schemas (ARCHITECTURE.md).
 * Snake_case wire names are kept verbatim — no camelCase transform layer.
 */
export type {
  ApiErrorBody,
  HealthResponse,
  PaginatedResponse,
  Warning,
} from './api';
export type { CreateProjectRequest, Project, UpdateProjectRequest } from './project';
export type {
  AchievementEntry,
  CertificationEntry,
  Document,
  EducationEntry,
  ExperienceEntry,
  JDUploadResponse,
  JdTextRequest,
  PersonalInfo,
  ProjectEntry,
  PublicationEntry,
  ParsedJD,
  ParsedResume,
  ResumeCreatedBy,
  ResumeSection,
  ResumeSourceFormat,
  ResumeUploadResponse,
  ResumeVersionSummary,
  SectionType,
  SkillGroup,
} from './document';
export type {
  AnalysisReport,
  AnalysisSuggestion,
  MatchedSkill,
  MissingSkill,
  RunAnalysisRequest,
  ScoreBreakdownEntry,
  ScoreComponent,
} from './analysis';
export type {
  ApplyEditResult,
  ApplyProposalRequest,
  ApplyProposalResponse,
  ChatIntent,
  ChatMessage,
  ChatMessageRequest,
  ChatStreamEvent,
  ChatTurn,
  EditAction,
  EditGuardrail,
  EditPlan,
  EditProposalDetail,
  EditProposalDetailEdit,
  EditPlanEdit,
  EditProposal,
  GuardrailIssue,
  ProposalStatus,
  RejectProposalResponse,
} from './chat';
export type {
  FileValidationStatus,
  GeneratedFile,
  GeneratedFileFormat,
  GenerationOutcome,
  GenerationOverflow,
  GenerationRequest,
  GenerationStatus,
  GenerationValidationStatus,
  OverflowSection,
  RequiredUserAction,
} from './generation';
