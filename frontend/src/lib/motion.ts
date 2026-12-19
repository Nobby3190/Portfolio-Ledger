import { createContext, useEffect, useLayoutEffect, useRef, useState } from 'react';

const QUERY = '(prefers-reduced-motion: reduce)';

/** True while the system asks for reduced motion; animations then show the end state at once. */
export function useReducedMotion(): boolean {
  const [reduce, setReduce] = useState(() => window.matchMedia(QUERY).matches);
  useEffect(() => {
    const mq = window.matchMedia(QUERY);
    const on = () => setReduce(mq.matches);
    mq.addEventListener('change', on);
    return () => mq.removeEventListener('change', on);
  }, []);
  return reduce;
}

/** Ids of the entries just saved, so their rows can flash once (DESIGN.md「動態與回饋」). */
export const FreshContext = createContext<ReadonlySet<number>>(new Set());

/** The same shape with `n` points, read off straight lines between the old ones. */
export function resample(values: number[], n: number): number[] {
  if (values.length === n || values.length === 0) return values;
  return Array.from({ length: n }, (_, i) => {
    const at = n > 1 ? (i / (n - 1)) * (values.length - 1) : 0;
    const k = Math.min(Math.floor(at), values.length - 1);
    const next = values[Math.min(k + 1, values.length - 1)];
    return values[k] + (next - values[k]) * (at - k);
  });
}

/** `target`, reached over `ms` from whatever is on screen when it changes (also part-way through a move).
 *  With a new number of points the old shape is resampled first. The first values show at once. */
export function useTween(target: number[], ms = 400): number[] {
  const reduce = useReducedMotion();
  const shown = useRef(target);
  const [, redraw] = useState(0);
  const key = target.join();
  useLayoutEffect(() => {
    const from = resample(shown.current, target.length);
    if (reduce || from.length !== target.length || shown.current.join() === key) {
      shown.current = target;
      redraw(n => n + 1);
      return;
    }
    let raf = 0;
    const t0 = performance.now();
    const step = (t: number) => {
      const p = Math.min(1, Math.max(0, (t - t0) / ms));
      const e = 1 - (1 - p) ** 3;
      shown.current = p < 1 ? target.map((v, i) => from[i] + (v - from[i]) * e) : target;
      redraw(n => n + 1);
      if (p < 1) raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [key, reduce, ms]);
  return shown.current;
}
