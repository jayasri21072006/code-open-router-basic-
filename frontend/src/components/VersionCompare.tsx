import type { ParsedResume } from '../types';

interface VersionCompareProps {
  base: ParsedResume;
  target: ParsedResume;
  baseLabel?: string;
  targetLabel?: string;
}

function getStageLabel(resume: ParsedResume, isLatest: boolean): string {
  if (resume.version_number === 1 && resume.created_by === 'upload') {
    return 'Original';
  }
  if (resume.created_by === 'edit_apply') {
    return isLatest ? 'Refined' : 'Draft';
  }
  return 'Uploaded';
}

function formatSkills(resume: ParsedResume): string[] {
  return resume.skills.flatMap((g) => g.items);
}

function SectionDiff({
  title,
  leftText,
  rightText,
}: {
  title: string;
  leftText: string;
  rightText: string;
}) {
  const changed = leftText.trim() !== rightText.trim();
  if (!leftText.trim() && !rightText.trim()) return null;

  return (
    <div className="rounded-lg border border-line bg-paper p-3">
      <div className="mb-2 flex items-center justify-between gap-2">
        <h4 className="text-xs font-semibold uppercase tracking-wide text-ink">{title}</h4>
        <span
          className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${
            changed
              ? 'bg-accent/15 text-accent'
              : 'bg-line/50 text-muted'
          }`}
        >
          {changed ? 'Modified' : 'Unchanged'}
        </span>
      </div>
      <div className="grid gap-3 md:grid-cols-2">
        <div className="rounded border border-line/70 bg-surface p-2.5">
          <p className="mb-1 text-[11px] font-medium text-muted">Base</p>
          <p className="whitespace-pre-line text-xs leading-relaxed text-muted">
            {leftText.trim() || '—'}
          </p>
        </div>
        <div className="rounded border border-line/70 bg-surface p-2.5">
          <p className="mb-1 text-[11px] font-medium text-muted">Refined</p>
          <p className="whitespace-pre-line text-xs leading-relaxed text-ink">
            {rightText.trim() || '—'}
          </p>
        </div>
      </div>
    </div>
  );
}

function formatEntries(
  entries: Array<{ title: string; subtitle?: string; bullets: string[] }>,
): string {
  return entries
    .map((e) => {
      const header = [e.title, e.subtitle].filter(Boolean).join(' — ');
      const bullets = e.bullets.map((b) => `• ${b}`).join('\n');
      return [header, bullets].filter(Boolean).join('\n');
    })
    .join('\n\n');
}

export default function VersionCompare({
  base,
  target,
  baseLabel,
  targetLabel,
}: VersionCompareProps) {
  const baseStage = baseLabel ?? `${getStageLabel(base, false)} (v${base.version_number})`;
  const targetStage = targetLabel ?? `${getStageLabel(target, true)} (v${target.version_number})`;

  const baseSkills = formatSkills(base);
  const targetSkills = formatSkills(target);
  const addedSkills = targetSkills.filter((s) => !baseSkills.includes(s));
  const removedSkills = baseSkills.filter((s) => !targetSkills.includes(s));

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-line bg-paper px-3 py-2 text-xs">
        <div>
          <span className="font-semibold text-ink">{baseStage}</span>
          <span className="mx-2 text-muted">→</span>
          <span className="font-semibold text-ink">{targetStage}</span>
        </div>
        <div className="flex flex-wrap gap-2 text-[11px] text-muted">
          {addedSkills.length > 0 ? (
            <span className="rounded-full bg-accent/15 px-2 py-0.5 font-medium text-accent">
              +{addedSkills.length} skills
            </span>
          ) : null}
          {removedSkills.length > 0 ? (
            <span className="rounded-full bg-line/60 px-2 py-0.5 font-medium text-muted">
              -{removedSkills.length} skills
            </span>
          ) : null}
        </div>
      </div>

      <SectionDiff
        title="Summary"
        leftText={base.summary ?? ''}
        rightText={target.summary ?? ''}
      />

      <SectionDiff
        title="Skills"
        leftText={baseSkills.join(', ')}
        rightText={targetSkills.join(', ')}
      />

      <SectionDiff
        title="Experience"
        leftText={formatEntries(
          base.experience.map((e) => ({
            title: [e.job_title, e.company].filter(Boolean).join(' · '),
            subtitle: [e.dates, e.location].filter(Boolean).join(' · '),
            bullets: e.bullets,
          })),
        )}
        rightText={formatEntries(
          target.experience.map((e) => ({
            title: [e.job_title, e.company].filter(Boolean).join(' · '),
            subtitle: [e.dates, e.location].filter(Boolean).join(' · '),
            bullets: e.bullets,
          })),
        )}
      />

      <SectionDiff
        title="Projects"
        leftText={formatEntries(
          base.projects.map((p) => ({
            title: p.name ?? 'Project',
            subtitle: p.technologies.join(', '),
            bullets: p.bullets,
          })),
        )}
        rightText={formatEntries(
          target.projects.map((p) => ({
            title: p.name ?? 'Project',
            subtitle: p.technologies.join(', '),
            bullets: p.bullets,
          })),
        )}
      />

      <SectionDiff
        title="Internships"
        leftText={formatEntries(
          base.internships.map((i) => ({
            title: [i.job_title, i.company].filter(Boolean).join(' · '),
            subtitle: i.dates ?? '',
            bullets: i.bullets,
          })),
        )}
        rightText={formatEntries(
          target.internships.map((i) => ({
            title: [i.job_title, i.company].filter(Boolean).join(' · '),
            subtitle: i.dates ?? '',
            bullets: i.bullets,
          })),
        )}
      />

      <SectionDiff
        title="Achievements"
        leftText={base.achievements.map((a) => `• ${a}`).join('\n')}
        rightText={target.achievements.map((a) => `• ${a}`).join('\n')}
      />
    </div>
  );
}
