import { useContext, useId, useLayoutEffect, useRef, useState } from 'react';
import { useTween } from '../lib/motion';
import { PrivacyContext } from '../lib/privacy';

// Series are told apart by weight and dash (plus a legend): the main series is the brand blue,
// the quiet one a lighter dashed tone. Red/green stay reserved for up/down.

/** 1,234 / 12.3萬 / 1.2億 — axis labels and tooltips for big TWD-ish numbers. */
export function compact(n: number): string {
  const a = Math.abs(n);
  const sign = n < 0 ? '−' : '';
  if (a >= 1e8) return `${sign}${(a / 1e8).toFixed(a >= 1e9 ? 0 : 1)}億`;
  if (a >= 1e4) return `${sign}${(a / 1e4).toLocaleString('en-US', { maximumFractionDigits: a >= 1e6 ? 0 : 1 })}萬`;
  return `${sign}${Math.round(a).toLocaleString('en-US')}`;
}

interface Series {
  name: string;
  values: (number | null)[]; // null (or a short array) leaves a gap
  dates?: string[]; // per-point label in the tooltip, when the series isn't on the x labels (a compared period)
  color?: string; // its own hue (a CSS colour/var) instead of the brand ink; each coloured main series gets an area
  style: 'main' | 'quiet'; // main: solid ink, quiet: dashed lighter ink
}

interface LineProps {
  labels: string[]; // x labels, one per point
  series: Series[];
  target?: { value: number; label: string };
  height?: number;
  ariaLabel: string;
  format?: (n: number) => string;
  fit?: boolean; // y axis spans the data instead of starting at 0
  area?: boolean; // soft fill under the first series
  marks?: { x: number; label: string }[]; // points on the first series; x in label positions (may be fractional)
  smooth?: boolean; // monotone curves instead of straight segments
  tipFormat?: (n: number) => string; // tooltip values, when they should differ from the axis
  legend?: boolean; // false when the page already keys the series (the figures above the chart)
}

type Pt = [number, number];

/** Runs of consecutive non-null points, so a missing value breaks the line instead of dropping to 0. */
function runs(values: (number | null)[], n: number, x: (i: number) => number, y: (v: number) => number): Pt[][] {
  const out: Pt[][] = [];
  let cur: Pt[] = [];
  for (let i = 0; i < n; i++) {
    const v = values[i];
    if (v == null) {
      if (cur.length) out.push(cur);
      cur = [];
    } else cur.push([x(i), y(v)]);
  }
  if (cur.length) out.push(cur);
  return out;
}

const f = (p: Pt) => `${p[0].toFixed(1)},${p[1].toFixed(1)}`;

/** A run as a path: straight, or a monotone cubic (Fritsch–Carlson), which never overshoots the data. */
function runPath(p: Pt[], smooth: boolean): string {
  const n = p.length;
  if (!smooth || n < 3) return `M${p.map(f).join('L')}`;
  const d = p.slice(1).map((q, i) => (q[1] - p[i][1]) / (q[0] - p[i][0]));
  const m = p.map((_, i) => (i === 0 ? d[0] : i === n - 1 ? d[n - 2] : d[i - 1] * d[i] <= 0 ? 0 : (d[i - 1] + d[i]) / 2));
  for (let i = 0; i < n - 1; i++) {
    if (d[i] === 0) {
      m[i] = m[i + 1] = 0;
      continue;
    }
    const a = m[i] / d[i];
    const b = m[i + 1] / d[i];
    const s = a * a + b * b;
    if (s > 9) {
      const t = 3 / Math.sqrt(s);
      m[i] = t * a * d[i];
      m[i + 1] = t * b * d[i];
    }
  }
  let out = `M${f(p[0])}`;
  for (let i = 0; i < n - 1; i++) {
    const h = (p[i + 1][0] - p[i][0]) / 3;
    out += `C${f([p[i][0] + h, p[i][1] + m[i] * h])} ${f([p[i + 1][0] - h, p[i + 1][1] - m[i + 1] * h])} ${f(p[i + 1])}`;
  }
  return out;
}

/** The element's pixel width, so the SVG viewBox matches it and text never scales. */
function useWidth(fallback = 680): [React.RefObject<HTMLDivElement | null>, number] {
  const ref = useRef<HTMLDivElement>(null);
  const [w, setW] = useState(fallback);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => setW(Math.max(240, Math.round(e.contentRect.width))));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return [ref, w];
}

const PAD = { top: 12, right: 12, bottom: 24, left: 52 };

function niceTicks(max: number, count = 3): number[] {
  if (max <= 0) return [0];
  const step0 = max / count;
  const mag = 10 ** Math.floor(Math.log10(step0));
  const step = [1, 2, 2.5, 5, 10].map(m => m * mag).find(s => s >= step0) ?? step0;
  const ticks = [0];
  while (ticks[ticks.length - 1] < max) ticks.push(ticks[ticks.length - 1] + step); // top tick covers the max
  return ticks;
}

/** One series as its line or the fill under it. When the values change it moves from the old shape to the new
 *  one, in shares of the plot height so a resize doesn't animate. A series with gaps fades in instead. */
function SeriesShape({ part, values, yMin, yMax, n, box, smooth, className, style, fill }: {
  part: 'line' | 'area';
  values: (number | null)[];
  yMin: number;
  yMax: number;
  n: number;
  box: { left: number; top: number; w: number; h: number };
  smooth: boolean;
  className: string;
  style?: React.CSSProperties;
  fill?: string;
}) {
  const share = (v: number) => (Math.max(v, yMin) - yMin) / (yMax - yMin);
  const whole = values.length >= n && values.slice(0, n).every(v => v != null);
  const moved = useTween(whole ? (values.slice(0, n) as number[]).map(share) : []);
  const tweening = whole && moved.length > 1;
  const pts: (number | null)[] = tweening ? moved : Array.from({ length: n }, (_, i) => (values[i] == null ? null : share(values[i]!)));
  const floor = box.top + box.h;
  const d = runs(pts, pts.length, i => box.left + (i / (pts.length - 1)) * box.w, v => floor - v * box.h)
    .map(run => runPath(run, smooth) + (part === 'area' ? `L${run[run.length - 1][0].toFixed(1)},${floor}L${run[0][0].toFixed(1)},${floor}Z` : ''))
    .join('');
  // The main line gets pathLength 1 so it can draw itself in with one dash offset;
  // the dashed quiet line keeps real lengths for its dash pattern.
  return <path key={whole ? 'whole' : values.join()} d={d} pathLength={part === 'line' && className.includes('draw') ? 1 : undefined} className={className} style={style} fill={fill} />;
}

export function LineChart({
  labels,
  series,
  target,
  height = 220,
  ariaLabel,
  format = compact,
  fit = false,
  area = false,
  marks = [],
  smooth = false,
  tipFormat = format,
  legend = true,
}: LineProps) {
  const fillId = `fill${useId().replace(/[^a-zA-Z0-9]/g, '')}`;
  const hidden = useContext(PrivacyContext);
  const [hover, setHover] = useState<number | null>(null);
  const svg = useRef<SVGSVGElement>(null);
  const [box, W] = useWidth();
  const n = labels.length;
  if (n < 2) return null;
  const all = series.flatMap(s => s.values.filter((v): v is number => v != null)).concat(target ? [target.value] : []);
  if (all.length === 0) return null;
  let yMin = 0;
  let ticks = niceTicks(Math.max(...all) * 1.05);
  if (fit) {
    const lo = Math.min(...all);
    const hi = Math.max(...all);
    const pad = (hi - lo) * 0.15 || hi * 0.02 || 1;
    yMin = lo - pad;
    ticks = [yMin + (hi + pad - yMin) / 2, hi + pad];
  }
  const yMax = ticks[ticks.length - 1] || 1;
  const iw = W - PAD.left - PAD.right;
  const ih = height - PAD.top - PAD.bottom;
  const x = (i: number) => PAD.left + (i / (n - 1)) * iw;
  const y = (v: number) => PAD.top + ih - ((Math.max(v, yMin) - yMin) / (yMax - yMin)) * ih;

  const plot = { yMin, yMax, n, smooth, box: { left: PAD.left, top: PAD.top, w: iw, h: ih } };

  function onMove(e: React.PointerEvent<SVGSVGElement>) {
    const r = svg.current!.getBoundingClientRect();
    const px = ((e.clientX - r.left) / r.width) * W;
    setHover(Math.min(n - 1, Math.max(0, Math.round(((px - PAD.left) / iw) * (n - 1)))));
  }

  const hx = hover != null ? x(hover) : 0;
  return (
    <figure className="chart">
      {legend && series.length > 1 && (
        <figcaption className="chart-legend">
          {series.map(s => (
            <span key={s.name}>
              <svg width="22" height="8" aria-hidden>
                <line x1="0" y1="4" x2="22" y2="4" className={`ln ${s.style}`} style={s.color ? { stroke: s.color } : undefined} />
              </svg>
              {s.name}
            </span>
          ))}
        </figcaption>
      )}
      <div className="chart-box" ref={box}>
        <svg
          ref={svg}
          viewBox={`0 0 ${W} ${height}`}
          role="img"
          aria-label={ariaLabel}
          onPointerMove={onMove}
          onPointerLeave={() => setHover(null)}
        >
          {ticks.map(t => (
            <g key={t}>
              <line x1={PAD.left} x2={W - PAD.right} y1={y(t)} y2={y(t)} className="grid" />
              {!hidden && (
                <text x={PAD.left - 8} y={y(t)} className="tick" textAnchor="end" dominantBaseline="middle">
                  {format(t)}
                </text>
              )}
            </g>
          ))}
          <text x={PAD.left} y={height - 6} className="tick">
            {labels[0]}
          </text>
          <text x={W - PAD.right} y={height - 6} className="tick" textAnchor="end">
            {labels[n - 1]}
          </text>
          {target && (
            <g>
              <line x1={PAD.left} x2={W - PAD.right} y1={y(target.value)} y2={y(target.value)} className="target" />
              <text x={W - PAD.right} y={y(target.value) - 6} className="tick strong" textAnchor="end">
                {target.label}
              </text>
            </g>
          )}
          {area &&
            series.map((s, k) =>
              s.style === 'main' && (k === 0 || s.color) ? (
                <g key={s.name}>
                  <defs>
                    <linearGradient id={`${fillId}${k}`} x1="0" y1="0" x2="0" y2="1">
                      <stop offset="0" className="area-top" style={s.color ? { stopColor: s.color } : undefined} />
                      <stop offset="1" className="area-bottom" style={s.color ? { stopColor: s.color } : undefined} />
                    </linearGradient>
                  </defs>
                  <SeriesShape part="area" values={s.values} {...plot} className="area-fill" fill={`url(#${fillId}${k})`} />
                </g>
              ) : null,
            )}
          {series.map(s => (
            <SeriesShape key={s.name} part="line" values={s.values} {...plot} className={`ln ${s.style} ${s.style === 'main' ? 'draw' : ''}`} style={s.color ? { stroke: s.color } : undefined} />
          ))}
          {placeMarks(
            marks
              .filter(mk => mk.x >= 0 && mk.x <= n - 1)
              .map(mk => {
                const vs = series[0].values;
                const i0 = Math.floor(mk.x);
                const i1 = Math.min(n - 1, i0 + 1);
                const a = vs[i0];
                const b = vs[i1];
                if (a == null || b == null) return null;
                return { ...mk, px: x(mk.x), py: y(a + (b - a) * (mk.x - i0)) };
              })
              .filter(mk => mk != null),
          ).map((mk, i) => (
            <g key={`${mk.label}${i}`} className="mark-at" style={{ transform: `translate(${mk.px}px, ${mk.py}px)` }}>
              <circle r="4.5" className="mark" />
              <text y={-10 - mk.row * 15} className="tick strong" textAnchor="middle">
                {mk.label}
              </text>
            </g>
          ))}
          {hover != null && (
            <g>
              <line y1={PAD.top} y2={PAD.top + ih} className="cross follow" style={{ transform: `translateX(${hx}px)` }} />
              {series.map(s => {
                const v = s.values[hover];
                return v == null ? null : <circle key={s.name} r="4" className={`dot follow ${s.style}`} style={{ fill: s.color, transform: `translate(${hx}px, ${y(v)}px)` }} />;
              })}
            </g>
          )}
        </svg>
        {hover != null && (
          <div className="tip" style={{ left: `${(hx / W) * 100}%` }}>
            <strong>{labels[hover]}</strong>
            {/* main series first, whatever order they're drawn in */}
            {[...series].sort((a, b) => Number(a.style !== 'main') - Number(b.style !== 'main')).map(s => {
              const v = s.values[hover];
              if (v == null) return null;
              return (
                <span key={s.name} className={s.dates || s.color ? 'tip-row' : undefined}>
                  {(s.dates || s.color) && <i className={`sw ${s.style}`} style={s.color ? { background: s.color } : undefined} aria-hidden />}
                  {s.dates ? s.dates[hover] : s.name} <b className="num">{hidden ? '••••' : tipFormat(v)}</b>
                </span>
              );
            })}
          </div>
        )}
      </div>
    </figure>
  );
}

/** A small line without axes, for a table row: the direction of the last weeks. */
export function Sparkline({ values, width = 72, height = 26, label }: { values: number[]; width?: number; height?: number; label: string }) {
  const lo = Math.min(...values);
  const span = Math.max(...values) - lo;
  const pts = values.map((v, i): Pt => [2 + (i / (values.length - 1)) * (width - 4), span ? height - 3 - ((v - lo) / span) * (height - 6) : height / 2]);
  return (
    <svg className="sparkline" viewBox={`0 0 ${width} ${height}`} width={width} height={height} role="img" aria-label={label}>
      <path d={runPath(pts, false)} pathLength={1} />
    </svg>
  );
}

interface BarsProps {
  data: { label: string; a: number; b: number; a_s: string; b_s: string }[];
  names: [string, string]; // a: quiet, b: main
  ariaLabel: string;
  height?: number;
  onPick?(index: number): void; // click a period
  selected?: number;
}

/** Two series per period, side by side; one y scale. */
export function PairBars({ data, names, ariaLabel, height = 180, onPick, selected }: BarsProps) {
  const hidden = useContext(PrivacyContext);
  const [hover, setHover] = useState<number | null>(null);
  const [box, W] = useWidth();
  const max = Math.max(1, ...data.flatMap(d => [d.a, d.b]));
  const ticks = niceTicks(max);
  const yMax = ticks[ticks.length - 1] || 1;
  const iw = W - PAD.left - PAD.right;
  const ih = height - PAD.top - PAD.bottom;
  const slot = iw / data.length;
  const bw = Math.min(22, slot / 3);
  const shares = useTween(data.flatMap(d => [d.a / yMax, d.b / yMax])); // another month: the bars grow or shrink to it
  const bar = (i: number) => {
    const v = shares.length === data.length * 2 ? shares[i] : 0;
    return { y: PAD.top + ih - v * ih, height: Math.max(0, v * ih) };
  };
  const y = (v: number) => PAD.top + ih - (v / yMax) * ih;
  return (
    <figure className="chart">
      <figcaption className="chart-legend">
        <span>
          <i className="sw quiet" />
          {names[0]}
        </span>
        <span>
          <i className="sw main" />
          {names[1]}
        </span>
      </figcaption>
      <div className="chart-box" ref={box}>
        <svg viewBox={`0 0 ${W} ${height}`} role="img" aria-label={ariaLabel} onPointerLeave={() => setHover(null)}>
          {ticks.map(t => (
            <g key={t}>
              <line x1={PAD.left} x2={W - PAD.right} y1={y(t)} y2={y(t)} className="grid" />
              {!hidden && (
                <text x={PAD.left - 8} y={y(t)} className="tick" textAnchor="end" dominantBaseline="middle">
                  {compact(t)}
                </text>
              )}
            </g>
          ))}
          {data.map((d, i) => {
            const cx = PAD.left + slot * i + slot / 2;
            return (
              <g
                key={i}
                onPointerEnter={() => setHover(i)}
                onClick={onPick ? () => onPick(i) : undefined}
                style={{ cursor: onPick ? 'pointer' : undefined, '--i': i } as React.CSSProperties}
              >
                <rect x={PAD.left + slot * i} y={PAD.top} width={slot} height={ih} rx="6" className={`hit ${hover === i ? 'on' : ''}`} />
                <rect x={cx - bw - 1} width={bw} {...bar(i * 2)} rx="2" className="bar quiet" />
                <rect x={cx + 1} width={bw} {...bar(i * 2 + 1)} rx="2" className="bar main" />
                <text x={cx} y={height - 6} className={`tick ${hover === i || selected === i ? 'strong' : ''}`} textAnchor="middle">
                  {d.label}
                </text>
              </g>
            );
          })}
        </svg>
        {hover != null && (
          <div className="tip" style={{ left: `${((PAD.left + slot * hover + slot / 2) / W) * 100}%` }}>
            <strong>{data[hover].label}</strong>
            <span>
              {names[0]} <b className="num">{hidden ? '••••' : data[hover].a_s}</b>
            </span>
            <span>
              {names[1]} <b className="num">{hidden ? '••••' : data[hover].b_s}</b>
            </span>
          </div>
        )}
      </div>
    </figure>
  );
}

interface DonutProps {
  slices: { key: string | number; label: string; value: number; amount: string; color: string }[]; // value: share, 0–1
  total: string; // shown in the middle until a slice is hovered
  totalLabel: string;
  ariaLabel: string;
  hover: number | null; // shared with the legend beside it
  onHover(i: number | null): void;
}

/** One ring, a slice per category; the middle shows the total or the hovered slice. */
export function Donut({ slices, total, totalLabel, ariaLabel, hover, onHover }: DonutProps) {
  const hidden = useContext(PrivacyContext);
  const gap = slices.length > 1 ? 0.6 : 0; // of 100, so neighbours in the same tone stay apart
  let at = 0;
  const h = hover == null ? null : slices[hover];
  return (
    <div className="donut">
      <svg viewBox="0 0 120 120" role="img" aria-label={ariaLabel} onPointerLeave={() => onHover(null)}>
        <circle cx="60" cy="60" r="48" className="donut-track" />
        {slices.map((s, i) => {
          const len = s.value * 100;
          const start = at;
          at += len;
          return (
            <circle
              key={s.key}
              cx="60"
              cy="60"
              r="48"
              pathLength="100"
              className={`donut-arc ${hover != null && hover !== i ? 'dim' : ''}`}
              style={{ stroke: s.color, '--i': i } as React.CSSProperties}
              strokeDasharray={`${Math.max(len - gap, 0.01)} ${100 - Math.max(len - gap, 0.01)}`}
              strokeDashoffset={-start}
              onPointerEnter={() => onHover(i)}
            />
          );
        })}
      </svg>
      <div className="donut-mid" aria-hidden>
        <span className="muted small ellipsis">{h ? h.label : totalLabel}</span>
        <strong className="num">{hidden ? '••••' : h ? h.amount : total}</strong>
        {h && <span className="num muted small">{Math.round(h.value * 100)}%</span>}
      </div>
    </div>
  );
}

/** Lifts a mark's label a row up when it would overlap the one before it (2026-10-23: two plans in the
 *  same year printed their names on top of each other). Widths are estimated: CJK ~12px, others ~7px. */
function placeMarks<T extends { label: string; px: number }>(marks: T[]): (T & { row: number })[] {
  const width = (t: string) => [...t].reduce((w, c) => w + (c.charCodeAt(0) > 0x2e80 ? 12 : 7), 0);
  const ends: number[] = []; // right edge of the last label on each row
  return [...marks]
    .sort((a, b) => a.px - b.px)
    .map(mk => {
      const half = width(mk.label) / 2 + 4;
      let row = ends.findIndex(end => mk.px - half >= end);
      if (row < 0) row = ends.length;
      ends[row] = mk.px + half;
      return { ...mk, row };
    });
}
