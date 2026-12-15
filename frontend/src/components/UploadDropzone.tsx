import { useId, useState } from 'react';
import type { DragEvent } from 'react';

interface UploadDropzoneProps {
  label: string;
  accept: string;
  disabled?: boolean;
  busy?: boolean;
  hint?: string;
  /** Optional stable input id so empty-state CTAs can focus/open the picker. */
  inputId?: string;
  onFile: (file: File) => void;
}

/** Labelled file picker with simple drag-and-drop (single file). */
export default function UploadDropzone({
  label,
  accept,
  disabled = false,
  busy = false,
  hint,
  inputId: inputIdProp,
  onFile,
}: UploadDropzoneProps) {
  const generatedId = useId();
  const inputId = inputIdProp ?? generatedId;
  const [dragOver, setDragOver] = useState(false);
  const effectiveDisabled = disabled || busy;

  function handleDrop(event: DragEvent<HTMLDivElement>): void {
    event.preventDefault();
    setDragOver(false);
    if (effectiveDisabled) return;
    const file = event.dataTransfer.files?.[0];
    if (file) onFile(file);
  }

  return (
    <div
      onDragOver={(event) => {
        if (!effectiveDisabled) {
          event.preventDefault();
          setDragOver(true);
        }
      }}
      onDragLeave={() => setDragOver(false)}
      onDrop={handleDrop}
      className={`rounded-xl border border-dashed px-3 py-3 transition ${
        dragOver ? 'border-accent bg-orange-50' : 'border-line bg-paper'
      }`}
    >
      <label htmlFor={inputId} className="block text-sm font-medium text-ink">
        {label}
      </label>
      <input
        id={inputId}
        type="file"
        accept={accept}
        disabled={effectiveDisabled}
        onChange={(event) => {
          const file = event.target.files?.[0];
          if (file) onFile(file);
          event.target.value = '';
        }}
        className="mt-2 block w-full max-w-sm text-sm text-muted file:mr-3 file:rounded-lg file:border file:border-line file:bg-white file:px-3 file:py-2 file:text-sm file:font-medium file:text-ink disabled:cursor-not-allowed disabled:opacity-60"
      />
      <p className="mt-1.5 text-xs text-muted">
        {busy ? 'Uploading and parsing…' : (hint ?? 'Or drag and drop a file here.')}
      </p>
      {busy ? (
        <div
          className="mt-2 h-1 overflow-hidden rounded-full bg-line"
          role="progressbar"
          aria-label="Upload in progress"
        >
          <div className="shimmer h-full w-1/3 rounded-full bg-accent" />
        </div>
      ) : null}
    </div>
  );
}
