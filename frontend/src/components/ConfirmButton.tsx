import { type ReactNode, useEffect, useState } from 'react';
import { ARMED_MS, pressConfirm } from '../lib/confirm';

/** A delete button that takes two presses: the first turns it into 「確定刪除？」 for a few seconds (2026-12-25). */
export function ConfirmButton({ children, onConfirm }: { children: ReactNode; onConfirm(): void }) {
  const [armedAt, setArmedAt] = useState<number | null>(null);
  useEffect(() => {
    if (armedAt == null) return;
    const t = setTimeout(() => setArmedAt(null), ARMED_MS);
    return () => clearTimeout(t);
  }, [armedAt]);
  return (
    <button
      type="button"
      className={`quiet danger ${armedAt != null ? 'armed' : ''}`}
      // Holding Enter clicks again and again (WKWebView too): only a key pressed anew counts.
      onKeyDown={e => e.repeat && e.key === 'Enter' && e.preventDefault()}
      onBlur={() => setArmedAt(null)}
      onClick={() => {
        const now = Date.now();
        const press = pressConfirm(armedAt, now);
        if (press === 'ignore') return;
        setArmedAt(press === 'ask' ? now : null);
        if (press === 'run') onConfirm();
      }}
    >
      <span aria-live="polite">{armedAt != null ? '確定刪除？' : children}</span>
    </button>
  );
}
