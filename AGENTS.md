# AGENTS.md — AI Resume Architect

## 1. PROJECT OVERVIEW

Project Name: AI Resume Architect

Project Type: Gemini-powered Conversational AI Resume Builder and Job Application Assistant.

Build a fully functional, intelligent resume editing application that allows users to upload their existing resumes, provide job descriptions, interact with an AI agent, and generate customized, ATS-friendly resumes.

This must NOT be a simple template-based resume generator.

The application must behave like an intelligent conversational AI document editing agent, similar to the interactive experience of Claude.

The AI must understand user instructions, analyse documents, make targeted changes, preserve formatting, and generate downloadable documents.

## 2. PRIMARY OBJECTIVE

The application must:

1. Allow users to upload existing resumes in PDF and DOCX formats.
2. Extract and understand resume content.
3. Accept job descriptions through text input or document upload.
4. Analyse the job description against the user's resume.
5. Identify missing skills, relevant experience, keywords, and improvement opportunities.
6. Allow users to communicate naturally with the AI agent.
7. Modify resume content based on conversational instructions.
8. Preserve the original resume's visual design and formatting.
9. Generate a customized ATS-friendly resume.
10. Export the final resume as PDF and DOCX.
11. Strictly maintain a ONE-PAGE resume output.

## 3. CORE NON-NEGOTIABLE REQUIREMENTS

### A. Original Template Preservation

This is one of the most important requirements.

When a user uploads an existing resume, preserve its original design as closely as technically possible.

Preserve:

- Font families.
- Font sizes.
- Bold and italic formatting.
- Text alignment.
- Margins.
- Paragraph spacing.
- Line spacing.
- Tables.
- Columns.
- Section headings.
- Bullet styles.
- Icons and symbols.
- Header and footer positioning.
- Page structure.
- Overall visual appearance.

Do not unnecessarily redesign the resume.

Do not automatically replace the user's original template with a generic resume template.

For DOCX input, use the original DOCX as the editing foundation whenever possible.

For PDF input, reconstruct the document layout while retaining the original visual structure as closely as possible.

If exact preservation is technically impossible, explain the limitation rather than silently changing the design.

### B. Strict One-Page Output

Every final resume must fit within ONE PAGE.

Both exported formats must be one page:

- PDF: Exactly one page.
- DOCX: Exactly one page.

Before generating the final document:

1. Check page dimensions.
2. Check margins.
3. Check content overflow.
4. Check paragraph spacing.
5. Check table dimensions.
6. Check font consistency.
7. Verify the final page count.

If content exceeds one page, intelligently optimize spacing and content length without removing important information or making the document unreadable.

Never simply shrink all fonts to an unreadable size.

Never delete important user information without permission.

If a one-page version cannot be produced while retaining all critical information, ask the user what can be shortened.

## 4. CONVERSATIONAL AI AGENT

The AI must operate as a dynamic conversational document editing agent.

Users should be able to give instructions naturally.

Example conversation:

User:
Tailor my resume for this Machine Learning Engineer position.

Agent:
I have analysed your resume and the job description. I identified relevant skills and areas that could be improved.

User:
Give more importance to Python, SQL, Machine Learning and Generative AI.

Agent:
I will update the skills section and emphasize relevant project experience.

User:
Improve my project descriptions.

Agent:
I will rewrite the descriptions using stronger action-oriented language without inventing achievements.

User:
Generate the final resume.

Agent:
Your updated resume is ready. Both PDF and DOCX versions are available.

### Agent Capabilities

The agent must:

- Understand conversational context.
- Remember the currently uploaded resume.
- Remember the active job description.
- Understand follow-up instructions.
- Modify specific resume sections.
- Explain proposed modifications.
- Ask clarification questions when required.
- Maintain document consistency.
- Generate final documents on command.
- Handle multiple rounds of revisions.

Do not make the user repeat information already provided in the current session.

## 5. GEMINI AI INTEGRATION

Use the Google Gemini API as the primary intelligence backend.

All Gemini interactions must happen through a secure backend service.

Never expose API keys in frontend code.

Create a dedicated Gemini service module.

Responsibilities:

- Resume analysis.
- Job description analysis.
- Resume-job matching.
- Skill gap identification.
- Resume content rewriting.
- Conversational responses.
- Section-level editing.
- Document generation instructions.

Use structured JSON outputs wherever appropriate.

Validate AI-generated structured responses before using them.

Do not allow Gemini to invent:

- Work experience.
- Internship details.
- Certifications.
- Educational qualifications.
- Technical skills.
- Project results.
- Numbers or achievements.

Only use information supplied by the user or present in the source resume.

## 6. RESUME ANALYSIS ENGINE

Build a dedicated resume analysis module.

Extract:

- Personal information.
- Professional summary.
- Technical skills.
- Education.
- Work experience.
- Internships.
- Projects.
- Certifications.
- Achievements.
- Publications, if available.

Create a structured internal representation of the resume.

Analyse the job description for:

- Required technical skills.
- Preferred skills.
- Experience requirements.
- Responsibilities.
- Qualifications.
- Important keywords.

Compare the resume with the job description.

Generate:

- Resume-job compatibility score.
- Matching skills.
- Missing skills.
- Relevant projects.
- Suggested improvements.
- Keyword recommendations.

Do not represent the compatibility score as an official ATS score.

## 7. DOCUMENT GENERATION ENGINE

Create a separate document generation module.

Required outputs:

1. DOCX.
2. PDF.

Recommended Python libraries:

- python-docx.
- PyMuPDF.
- pdfplumber.
- ReportLab where PDF reconstruction is necessary.
- LibreOffice headless for DOCX-to-PDF conversion where available.

Prefer editing the original DOCX instead of recreating it from scratch.

For PDF input, extract text and layout information before reconstructing the document.

Use temporary files safely.

Validate the generated documents before making them available to the user.

The exported DOCX and PDF must contain the same finalized resume content.

## 8. USER INTERFACE

Build a modern, professional interface.

The design should feel like a combination of:

- Claude conversational interface.
- Modern AI document editor.
- Professional resume workspace.

### Main Dashboard

Include:

- Application logo and project name.
- New Resume Project.
- Recent Resume Projects.
- Uploaded Documents.
- Resume Analysis.
- Job Description Workspace.
- AI Chat Assistant.
- Generated Documents.

### Resume Workspace

Include:

- Original resume preview.
- Job description panel.
- Resume analysis panel.
- AI conversation panel.
- Document generation controls.

### Chat Interface

Provide:

- Message input.
- Send button.
- Conversation history.
- File upload support.
- AI response streaming where supported.
- Generate Resume action.
- Download PDF.
- Download DOCX.

Do not overcrowd the interface.

Use a responsive layout suitable for desktop and mobile.

## 9. FILE MANAGEMENT

Support:

- PDF uploads.
- DOCX uploads.
- TXT job descriptions.
- PDF job descriptions.
- DOCX job descriptions.

Requirements:

- Validate file extensions and MIME types.
- Apply upload size limits.
- Use unique temporary filenames.
- Avoid unsafe file execution.
- Handle corrupted documents.
- Protect uploaded personal information.
- Delete temporary files when they are no longer needed.
- Do not share uploaded documents externally without user consent.

## 10. SUGGESTED PROJECT ARCHITECTURE

Use a modular architecture.

Suggested structure:

ai-resume-architect/
│
├── AGENTS.md
├── README.md
├── requirements.txt
├── .env.example
├── .gitignore
│
├── backend/
│   ├── main.py
│   ├── config.py
│   │
│   ├── agents/
│   │   ├── resume_agent.py
│   │   ├── conversation_agent.py
│   │   └── job_matching_agent.py
│   │
│   ├── services/
│   │   ├── gemini_service.py
│   │   ├── resume_parser.py
│   │   ├── jd_parser.py
│   │   ├── resume_analyzer.py
│   │   └── document_generator.py
│   │
│   ├── document_engine/
│   │   ├── docx_editor.py
│   │   ├── pdf_editor.py
│   │   ├── layout_preserver.py
│   │   └── document_validator.py
│   │
│   ├── models/
│   ├── routes/
│   └── utils/
│
├── frontend/
│   ├── src/
│   ├── components/
│   ├── pages/
│   └── assets/
│
├── tests/
│   ├── test_resume_parser.py
│   ├── test_gemini_service.py
│   ├── test_document_generation.py
│   └── test_one_page_validation.py
│
└── storage/
    ├── uploads/
    └── generated/

The architecture can be adjusted based on the actual framework selected.

## 11. TECHNOLOGY STACK

Preferred stack:

Backend:
- Python.
- FastAPI.
- Google Gemini API.
- Pydantic.

Frontend:
- React.
- TypeScript.
- Tailwind CSS.

Document processing:
- python-docx.
- PyMuPDF.
- pdfplumber.
- LibreOffice.

Database:
- SQLite initially.
- PostgreSQL when scaling is required.

AI:
- Gemini API.

Keep the architecture modular so that the backend can later be integrated into a native Android application.

## 12. ERROR HANDLING

Handle:

- Invalid file uploads.
- Empty resumes.
- Missing job descriptions.
- Unsupported document formats.
- Gemini API failures.
- API quota limits.
- Network failures.
- Document parsing failures.
- Document generation failures.
- PDF conversion failures.
- Multi-page output.
- Formatting inconsistencies.

Display understandable error messages.

Never crash the entire application because of one failed document operation.

## 13. TESTING AND QUALITY ASSURANCE

Create automated tests for:

- Resume upload.
- Resume text extraction.
- DOCX formatting preservation.
- PDF parsing.
- Job description extraction.
- Gemini API integration.
- Conversational context.
- Resume content modification.
- PDF generation.
- DOCX generation.
- One-page validation.
- Download functionality.

Use sample resumes with different layouts for testing.

Compare the original and generated document layouts.

Do not declare the application complete just because the UI works.

The document generation pipeline must also work correctly.

## 14. DEVELOPMENT RULES FOR THE CODING AGENT

Follow these rules throughout development:

1. Inspect the existing project before modifying files.
2. Do not overwrite working code unnecessarily.
3. Build features incrementally.
4. Use modular, reusable Python code.
5. Follow OOP principles wherever appropriate.
6. Keep API keys in environment variables.
7. Never hardcode secrets.
8. Use proper exception handling.
9. Add meaningful comments.
10. Maintain a requirements.txt file.
11. Test every major feature.
12. Do not create fake buttons or placeholder functionality.
13. Do not claim a feature works unless it has been tested.
14. Keep README.md updated.
15. Maintain clean separation between frontend, backend, AI services and document processing.

## 15. DEVELOPMENT PHASES

Build the application in the following order.

Phase 1: Project Setup
- Inspect the development environment.
- Create the project structure.
- Configure Python and frontend dependencies.
- Configure environment variables.
- Create the initial application.

Phase 2: Resume Upload and Parsing
- Implement PDF and DOCX upload.
- Extract resume content.
- Build structured resume representation.
- Display extracted information.

Phase 3: Job Description Analysis
- Implement JD upload and text input.
- Analyse job requirements.
- Implement resume-job matching.

Phase 4: Gemini Conversational Agent
- Integrate Gemini.
- Build conversation history.
- Implement contextual instructions.
- Implement section-level resume editing.

Phase 5: Document Editing Engine
- Implement original DOCX editing.
- Preserve formatting.
- Implement PDF reconstruction.
- Build document validation.

Phase 6: Resume Generation
- Generate final PDF.
- Generate final DOCX.
- Implement strict one-page validation.
- Implement downloads.

Phase 7: UI and Mobile Responsiveness
- Complete dashboard.
- Complete conversational interface.
- Add document previews.
- Optimize mobile experience.

Phase 8: Testing and Deployment
- Run automated tests.
- Fix errors.
- Test multiple resume templates.
- Validate generated files.
- Prepare deployment documentation.

## 16. FINAL PRODUCT EXPECTATION

The final product must be a fully functional AI Resume Architect.

A user should be able to:

1. Open the application.
2. Upload an existing resume.
3. Provide a job description.
4. Talk naturally with the AI agent.
5. Ask the agent to improve specific resume sections.
6. Review proposed changes.
7. Request additional modifications.
8. Generate the final one-page resume.
9. Download PDF and DOCX.

The experience should be smooth, intelligent, reliable and professional.

IMPORTANT:

Prioritize document formatting preservation, conversational intelligence, factual accuracy and one-page generation over unnecessary visual effects.

Build a real working product, not a prototype filled with placeholder buttons.
