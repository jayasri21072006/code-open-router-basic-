/**
 * Minimal inline SVG icons (stroke style, no emoji, no new deps).
 * Decorative only — always rendered aria-hidden; accessible names come
 * from the surrounding button/label text.
 */

interface IconProps {
  className?: string;
}

function Base({ className, children }: IconProps & { children: React.ReactNode }) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className}
      aria-hidden="true"
      focusable="false"
    >
      {children}
    </svg>
  );
}

export function IconHome({ className }: IconProps) {
  return (
    <Base className={className}>
      <path d="M3 10.5 12 3l9 7.5" />
      <path d="M5 9.5V21h14V9.5" />
      <path d="M9.5 21v-6h5v6" />
    </Base>
  );
}

export function IconFolder({ className }: IconProps) {
  return (
    <Base className={className}>
      <path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" />
    </Base>
  );
}

export function IconDocument({ className }: IconProps) {
  return (
    <Base className={className}>
      <path d="M6 2h8l4 4v16H6z" />
      <path d="M14 2v4h4" />
      <path d="M9 13h6" />
      <path d="M9 17h6" />
    </Base>
  );
}

export function IconHistory({ className }: IconProps) {
  return (
    <Base className={className}>
      <path d="M3 12a9 9 0 1 0 3-6.7L3 8" />
      <path d="M3 3v5h5" />
      <path d="M12 7v5l3 2" />
    </Base>
  );
}

export function IconSettings({ className }: IconProps) {
  return (
    <Base className={className}>
      <circle cx="12" cy="12" r="3" />
      <path d="M12 2.5v3M12 18.5v3M2.5 12h3M18.5 12h3M5 5l2.1 2.1M16.9 16.9 19 19M19 5l-2.1 2.1M7.1 16.9 5 19" />
    </Base>
  );
}

export function IconChevronDown({ className }: IconProps) {
  return (
    <Base className={className}>
      <path d="M6 9l6 6 6-6" />
    </Base>
  );
}

export function IconChevronLeft({ className }: IconProps) {
  return (
    <Base className={className}>
      <path d="M15 6l-6 6 6 6" />
    </Base>
  );
}

export function IconChevronRight({ className }: IconProps) {
  return (
    <Base className={className}>
      <path d="M9 6l6 6-6 6" />
    </Base>
  );
}

export function IconSparkles({ className }: IconProps) {
  return (
    <Base className={className}>
      <path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9z" />
      <path d="M19 15.5l.8 2.2 2.2.8-2.2.8-.8 2.2-.8-2.2-2.2-.8 2.2-.8z" />
      <path d="M5 16.5v3M3.5 18h3" />
    </Base>
  );
}

export function IconUpload({ className }: IconProps) {
  return (
    <Base className={className}>
      <path d="M12 16V4" />
      <path d="M6 10l6-6 6 6" />
      <path d="M4 20h16" />
    </Base>
  );
}

export function IconBriefcase({ className }: IconProps) {
  return (
    <Base className={className}>
      <rect x="3" y="7.5" width="18" height="13" rx="2" />
      <path d="M8.5 7.5V5a2 2 0 0 1 2-2h3a2 2 0 0 1 2 2v2.5" />
      <path d="M3 13h18" />
    </Base>
  );
}

export function IconChart({ className }: IconProps) {
  return (
    <Base className={className}>
      <path d="M4 20V10" />
      <path d="M10 20V4" />
      <path d="M16 20v-7" />
      <path d="M21 20H3" />
    </Base>
  );
}

export function IconDownload({ className }: IconProps) {
  return (
    <Base className={className}>
      <path d="M12 4v12" />
      <path d="M6 10l6 6 6-6" />
      <path d="M4 20h16" />
    </Base>
  );
}
