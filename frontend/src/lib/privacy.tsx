import { createContext, useContext, useEffect, useState } from 'react';
import { useReducedMotion } from './motion';

export const PrivacyContext = createContext(false);

/** A money string, masked while privacy mode is on. Percentages are left alone by callers. */
export function Money({ value, className }: { value: string | null | undefined; className?: string }) {
  const hidden = useContext(PrivacyContext);
  if (value == null) return null;
  return <span className={className}>{hidden ? value.replace(/[\d,.]+/, '••••') : value}</span>;
}

// The last number each rolling figure showed, so it rolls on from there after a remount.
const shown = new Map<string, number>();
const SPLIT = /^([^\d]*)([\d,]+(?:\.(\d+))?)(.*)$/;

/** Money for the big figures: rolls from the last shown value to the new one (0 the first time; with
 *  `settled` the first value just shows, for table rows). `open`: a market price, never masked. */
export function RollingMoney({ id, value, className, settled = false, open = false }: { id: string; value: string | null | undefined; className?: string; settled?: boolean; open?: boolean }) {
  const hidden = useContext(PrivacyContext) && !open;
  const reduce = useReducedMotion();
  const m = value == null ? null : SPLIT.exec(value);
  const target = m ? Number(m[2].replace(/,/g, '')) : null;
  const still = hidden || reduce || target == null;
  const [n, setN] = useState(() => (still ? target : (shown.get(id) ?? (settled ? target : 0))));

  useEffect(() => {
    if (target == null) return;
    const from = shown.get(id) ?? (settled ? target : 0);
    if (still || from === target) {
      shown.set(id, target);
      setN(target);
      return;
    }
    let raf = 0;
    const t0 = performance.now();
    const step = (t: number) => {
      const p = Math.min(1, (t - t0) / 450);
      const v = from + (target - from) * (1 - (1 - p) ** 3);
      shown.set(id, v);
      setN(v);
      if (p < 1) raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [id, target, still, settled]);

  if (value == null) return null;
  if (hidden || !m || n == null || n === target) return open ? <span className={className}>{value}</span> : <Money className={className} value={value} />;
  const digits = m[3]?.length ?? 0;
  const text = n.toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits });
  return (
    <span className={className}>
      <span aria-hidden>
        {m[1]}
        {text}
        {m[4]}
      </span>
      <span className="visually-hidden">{value}</span>
    </span>
  );
}

export function signClass(sign: number): string {
  return sign > 0 ? 'up' : sign < 0 ? 'down' : '';
}

/** An up/down arrow for a change; takes the colour of the figure it sits in. Shown in privacy mode too. */
export function Trend({ sign }: { sign: number }) {
  if (!sign) return null;
  return (
    <svg className="trend-arrow" viewBox="0 0 12 12" width="11" height="11" aria-hidden>
      <path d={sign > 0 ? 'M6 10V2M2.5 5.5 6 2l3.5 3.5' : 'M6 2v8M2.5 6.5 6 10l3.5-3.5'} />
    </svg>
  );
}
