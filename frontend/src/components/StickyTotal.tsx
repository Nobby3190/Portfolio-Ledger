import { useEffect, useState } from 'react';
import { useReducedMotion } from '../lib/motion';
import { Money, signClass, Trend } from '../lib/privacy';
import type { State } from '../types';

/** A slim bar with the total, shown while the dashboard's own figures are scrolled out above (2026-12-19). */
export function StickyTotal({ state }: { state: State }) {
  const reduce = useReducedMotion();
  const [on, setOn] = useState(false);
  useEffect(() => {
    const figures = document.querySelector('.board .hero-tabs');
    if (!figures) return;
    const io = new IntersectionObserver(([e]) => setOn(!e.isIntersecting && e.boundingClientRect.top < 0));
    io.observe(figures);
    return () => io.disconnect();
  }, []);
  return (
    <div className="sticky-total">
      <div className={`sticky-bar ${on ? 'on' : ''}`} inert={!on}>
        <div className="sticky-in">
          <span>
            <span className="muted">總資產</span> <Money className="num strong" value={`NT$ ${state.total}`} />
          </span>
          {state.holdings.length > 0 && (
            <span className={`trend-line ${signClass(state.day_sign)}`}>
              <span className="muted">最近交易日</span> <Trend sign={state.day_sign} />
              <Money className="num" value={state.day_change} />
              {state.day_change_pct && <span className="num">（{state.day_change_pct}）</span>}
            </span>
          )}
          <button type="button" className="quiet" onClick={() => window.scrollTo({ top: 0, behavior: reduce ? 'auto' : 'smooth' })}>
            回到頂端
          </button>
        </div>
      </div>
    </div>
  );
}
