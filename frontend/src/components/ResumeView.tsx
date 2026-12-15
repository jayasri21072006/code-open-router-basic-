import type { ParsedResume } from '../types';
import WarningsList from './WarningsList';

function SectionTitle({ children }: { children: string }) {
  return <h3 className="text-sm font-semibold text-ink">{children}</h3>;
}

function Chips({ items }: { items: string[] }) {
  if (items.length === 0) return <p className="text-sm text-muted">—</p>;
  return (
    <ul className="flex flex-wrap gap-1.5">
      {items.map((item) => (
        <li
          key={item}
          className="rounded-full border border-line bg-paper px-2.5 py-1 text-xs font-medium text-ink"
        >
          {item}
        </li>
      ))}
    </ul>
  );
}

function Bullets({ items }: { items: string[] }) {
  if (items.length === 0) return null;
  return (
    <ul className="mt-1 list-disc space-y-0.5 pl-5 text-sm leading-relaxed text-muted">
      {items.map((bullet, index) => (
        <li key={index}>{bullet}</li>
      ))}
    </ul>
  );
}

function joinParts(parts: Array<string | null | undefined>): string {
  return parts.filter((part) => part && part.trim().length > 0).join(' · ');
}

/**
 * Readable rendering of the backend's ParsedResume public view (§9.4).
 * Display formatting only — the structured arrays are shown as returned;
 * if a parser produced only raw sections, those are listed as fallback.
 */
export default function ResumeView({ resume }: { resume: ParsedResume }) {
  const info = resume.personal_info;
  const contact = joinParts([info.email, info.phone, info.location]);
  const hasStructured =
    resume.experience.length > 0 ||
    resume.projects.length > 0 ||
    resume.education.length > 0 ||
    resume.skills.some((group) => group.items.length > 0) ||
    resume.summary !== null;
  const hasInternships = resume.internships.length > 0;
  const hasCertifications = resume.certifications.length > 0;
  const hasAchievements = resume.achievements.length > 0;
  const hasPublications = resume.publications.length > 0;

  return (
    <div className="space-y-4">
      <WarningsList warnings={resume.warnings} />

      <div>
        <p className="text-base font-semibold text-ink">{info.full_name ?? 'Unnamed resume'}</p>
        {contact ? <p className="text-sm text-muted">{contact}</p> : null}
        {info.links.length > 0 ? (
          <p className="mt-0.5 break-words text-sm text-muted">{info.links.join(' · ')}</p>
        ) : null}
      </div>

      {resume.summary ? (
        <div>
          <SectionTitle>Summary</SectionTitle>
          <p className="mt-1 whitespace-pre-line text-sm leading-relaxed text-muted">
            {resume.summary}
          </p>
        </div>
      ) : null}

      {resume.skills.length > 0 ? (
        <div>
          <SectionTitle>Skills</SectionTitle>
          <div className="mt-2 space-y-2">
            {resume.skills.map((group, index) => (
              <div key={index}>
                {group.category ? (
                  <p className="mb-1 text-xs font-medium text-muted">{group.category}</p>
                ) : null}
                <Chips items={group.items} />
              </div>
            ))}
          </div>
        </div>
      ) : null}

      {hasStructured ? (
        <>
          {resume.experience.length > 0 ? (
            <div>
              <SectionTitle>Experience</SectionTitle>
              <div className="mt-2 space-y-3">
                {resume.experience.map((entry, index) => (
                  <div key={index}>
                    <p className="text-sm font-medium text-ink">
                      {joinParts([entry.job_title, entry.company]) || 'Role'}
                    </p>
                    <p className="text-xs text-muted">
                      {joinParts([entry.dates, entry.location])}
                    </p>
                    <Bullets items={entry.bullets} />
                  </div>
                ))}
              </div>
            </div>
          ) : null}

          {hasInternships ? (
            <div>
              <SectionTitle>Internships</SectionTitle>
              <div className="mt-2 space-y-3">
                {resume.internships.map((entry, index) => (
                  <div key={index}>
                    <p className="text-sm font-medium text-ink">
                      {joinParts([entry.job_title, entry.company]) || 'Internship'}
                    </p>
                    <p className="text-xs text-muted">
                      {joinParts([entry.dates, entry.location])}
                    </p>
                    <Bullets items={entry.bullets} />
                  </div>
                ))}
              </div>
            </div>
          ) : null}

          {resume.projects.length > 0 ? (
            <div>
              <SectionTitle>Projects</SectionTitle>
              <div className="mt-2 space-y-3">
                {resume.projects.map((project, index) => (
                  <div key={index}>
                    <p className="text-sm font-medium text-ink">{project.name ?? 'Project'}</p>
                    {project.description ? (
                      <p className="mt-0.5 whitespace-pre-line text-sm leading-relaxed text-muted">
                        {project.description}
                      </p>
                    ) : null}
                    {project.technologies.length > 0 ? (
                      <div className="mt-1.5">
                        <Chips items={project.technologies} />
                      </div>
                    ) : null}
                    <Bullets items={project.bullets} />
                  </div>
                ))}
              </div>
            </div>
          ) : null}

          {resume.education.length > 0 ? (
            <div>
              <SectionTitle>Education</SectionTitle>
              <ul className="mt-2 space-y-2">
                {resume.education.map((entry, index) => (
                  <li key={index} className="text-sm text-muted">
                    <span className="font-medium text-ink">
                      {joinParts([entry.degree, entry.field]) || 'Education'}
                    </span>
                    {entry.institution ? <> · {entry.institution}</> : null}
                    {entry.dates ? <> · {entry.dates}</> : null}
                    {entry.description ? (
                      <span className="block whitespace-pre-line">{entry.description}</span>
                    ) : null}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </>
      ) : resume.sections.length > 0 ? (
        <div>
          <SectionTitle>Extracted sections</SectionTitle>
          <div className="mt-2 space-y-3">
            {resume.sections.map((section) => (
              <div key={section.section_id}>
                <p className="text-sm font-medium text-ink">
                  {section.heading ?? section.section_type}
                </p>
                <p className="mt-0.5 whitespace-pre-line text-sm leading-relaxed text-muted">
                  {section.text}
                </p>
              </div>
            ))}
          </div>
        </div>
      ) : (
        <p className="text-sm text-muted">
          No structured sections were extracted from this resume by the backend.
        </p>
      )}

      {hasCertifications ? (
        <div>
          <SectionTitle>Certifications</SectionTitle>
          <ul className="mt-1 list-disc space-y-0.5 pl-5 text-sm text-muted">
            {resume.certifications.map((cert, index) => (
              <li key={index}>
                <span className="font-medium text-ink">{cert.name}</span>
                {joinParts([cert.issuer, cert.year_or_dates])
                  ? ` · ${joinParts([cert.issuer, cert.year_or_dates])}`
                  : ''}
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {hasAchievements ? (
        <div>
          <SectionTitle>Achievements</SectionTitle>
          <ul className="mt-1 list-disc space-y-0.5 pl-5 text-sm text-muted">
            {resume.achievements.map((item, index) => (
              <li key={index}>
                <span className="font-medium text-ink">{item.title}</span>
                {item.description ? ` — ${item.description}` : ''}
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {hasPublications ? (
        <div>
          <SectionTitle>Publications</SectionTitle>
          <ul className="mt-1 list-disc space-y-0.5 pl-5 text-sm text-muted">
            {resume.publications.map((item, index) => (
              <li key={index}>
                <span className="font-medium text-ink">{item.title}</span>
                {joinParts([item.venue, item.year_or_dates])
                  ? ` · ${joinParts([item.venue, item.year_or_dates])}`
                  : ''}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </div>
  );
}
