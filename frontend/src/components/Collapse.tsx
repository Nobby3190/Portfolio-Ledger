import { type ReactNode, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { useReducedMotion } from '../lib/motion';

const MS = 220; // matches .collapse in styles.css

/** Children that slide open and shut. They stay mounted until the closing ends, and are clipped only
 *  while moving, so a menu inside can still hang out. Nothing is rendered while shut. */
export function Collapse({ open, children, onClosed }: { open: boolean; children: ReactNode; onClosed?(): void }) {
  const reduce = useReducedMotion();
  const [mounted, setMounted] = useState(open);
  const [tall, setTall] = useState(open);
  const [moving, setMoving] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const last = useRef(children);
  if (open) last.current = children; // what to keep showing while it shuts
  const closed = useRef(onClosed);
  closed.current = onClosed;

  useLayoutEffect(() => {
    if (open) setMounted(true);
  }, [open]);

  useLayoutEffect(() => {
    if (!mounted || open === tall) return;
    box.current?.getBoundingClientRect(); // settle the old height, so the change below is a transition
    setMoving(true);
    setTall(open);
  }, [open, mounted, tall]);

  useEffect(() => {
    if (!moving) return;
    const t = setTimeout(
      () => {
        setMoving(false);
        if (!open) {
          setMounted(false);
          closed.current?.();
        }
      },
      reduce ? 0 : MS + 20,
    );
    return () => clearTimeout(t);
  }, [moving, open, reduce]);

  if (!mounted) return null;
  return (
    <div ref={box} className={`collapse ${tall ? 'open' : ''} ${moving || !tall ? 'moving' : ''}`} inert={!open}>
      <div>{last.current}</div>
    </div>
  );
}
