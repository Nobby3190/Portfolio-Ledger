import { Fragment, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { readSort, saveSort, type SortKey, sortHoldings } from '../lib/holdings';
import { useReducedMotion } from '../lib/motion';
import { Money, RollingMoney, signClass, Trend } from '../lib/privacy';
import type { Closed, Holding, HoldingDca, TxRow } from '../types';
import { TxLine } from './Activity';
import { Sparkline } from './Charts';
import { Collapse } from './Collapse';
import { FundamentalsBlock } from './Fundamentals';
import { NoteBlock } from './Notes';

const PAGE = 7;

interface Props {
  holdings: Holding[];
  closed: Closed[];
  value: string;
  unrealized: string;
  unrealizedSign: number;
  unrealizedPct: string | null;
  dayChange: string;
  dayChangePct: string | null;
  daySign: number;
  totalReturn: string;
  totalReturnPct: string | null;
  returnSign: number;
  xirr: string | null;
  transactions: TxRow[];
  today: string;
  onEdit(id: number): void;
  onBuy(): void;
}

const COLUMNS: [SortKey, string, string][] = [
  ['day', '現價／漲跌', ''],
  ['value', '市值／股數', 'hide-sm'],
  ['pnl', '未實現損益', ''],
];

/** Rows glide when their order or page changes: a new page comes in from its side; after sorting (or when new
 *  quotes reorder them) each row slides from where it was, and rows new to the page fade in. */
function useRowMotion(table: React.RefObject<HTMLDivElement | null>, order: string, page: number) {
  const reduce = useReducedMotion();
  const was = useRef<{ order: string; page: number; tops: Map<string, number> } | null>(null);
  useLayoutEffect(() => {
    const rows = [...(table.current?.querySelectorAll<HTMLElement>('[data-symbol]') ?? [])];
    const tops = new Map(rows.map(el => [el.dataset.symbol!, el.offsetTop]));
    const old = was.current;
    was.current = { order, page, tops };
    if (!old || reduce || old.order === order) return;
    const opts = { duration: 250, easing: 'cubic-bezier(0.2, 0.8, 0.2, 1)' };
    for (const el of rows) {
      const from = old.tops.get(el.dataset.symbol!);
      const now = tops.get(el.dataset.symbol!)!;
      if (from == null) {
        const dx = old.page === page ? 0 : page > old.page ? 16 : -16;
        el.animate([{ opacity: 0, transform: `translateX(${dx}px)` }, { opacity: 1, transform: 'none' }], { ...opts, duration: 200 });
      } else if (from !== now) el.animate([{ transform: `translateY(${from - now}px)` }, { transform: 'none' }], opts);
    }
  });
}

/** Which prices just changed, and which way, for a moment after new quotes arrive. */
function usePriceTicks(holdings: Holding[]): Map<string, number> {
  const seen = useRef<Map<string, number> | null>(null);
  const [ticks, setTicks] = useState<Map<string, number>>(new Map());
  useEffect(() => {
    const now = new Map(holdings.filter(h => h.close != null).map(h => [h.symbol, Number(h.close!.replace(/,/g, ''))]));
    const old = seen.current;
    seen.current = now;
    if (!old) return;
    const moved = [...now].filter(([k, v]) => old.has(k) && old.get(k) !== v).map(([k, v]): [string, number] => [k, Math.sign(v - old.get(k)!)]);
    if (moved.length > 0) setTicks(new Map(moved));
  }, [holdings]);
  useEffect(() => {
    if (ticks.size === 0) return;
    const t = setTimeout(() => setTicks(new Map()), 1600);
    return () => clearTimeout(t);
  }, [ticks]);
  return ticks;
}

/** 持股: first card under the totals, since tracking investments is what the app is for (2026-10-13).
 *  Every investment figure is shown here and only here: value, unrealized, day change, total return. */
export function Holdings(props: Props) {
  const { holdings, closed, transactions, onEdit, onBuy } = props;
  const [open, setOpen] = useState<string | null>(null);
  const [showClosed, setShowClosed] = useState(false);
  const [page, setPage] = useState(0);
  const table = useRef<HTMLDivElement>(null);
  const [fullHeight, setFullHeight] = useState<number>();
  const [sort, setSort] = useState(readSort);
  const ticks = usePriceTicks(holdings);
  // Seven rows a page keeps the card's height fixed however many holdings there are (2026-10-17).
  const pages = Math.ceil(holdings.length / PAGE);
  const at = Math.min(page, Math.max(0, pages - 1)); // a sale can remove the last page
  const shown = sortHoldings(holdings, sort).slice(at * PAGE, (at + 1) * PAGE);
  useRowMotion(table, shown.map(h => h.symbol).join(), at);
  // A short last page keeps a full page's height, so the cards below don't jump when paging.
  useLayoutEffect(() => {
    // (a row still sliding shut would make it too tall)
    if (shown.length === PAGE && open === null && table.current && !table.current.querySelector('.collapse')) setFullHeight(table.current.offsetHeight);
  });
  if (holdings.length === 0 && closed.length === 0) {
    return (
      <section className="card span-8" aria-labelledby="holdings-h">
        <header className="card-head">
          <h2 id="holdings-h">投資</h2>
          <button type="button" className="primary" onClick={onBuy}>
            ＋ 記一筆買進
          </button>
        </header>
        <p className="muted">記下買進的股票或 ETF 後，這裡會顯示每一檔的市值、損益和每天的漲跌。以前買的用「買進 → 補登」記，不會再扣現金。</p>
      </section>
    );
  }
  const txsOf = (ids: number[]) => transactions.filter(t => ids.includes(t.id));
  const top = Math.max(0.0001, ...holdings.map(h => h.weight));
  const turn = (to: number) => {
    setPage(to);
    setOpen(null);
  };
  const sortBy = (key: SortKey) => {
    const next = { key, desc: sort.key === key ? !sort.desc : true };
    setSort(next);
    saveSort(next);
    turn(0);
  };

  return (
    <section className="card span-8" aria-labelledby="holdings-h">
      <header className="card-head">
        <h2 id="holdings-h">持股</h2>
        {holdings.length > 0 && (
          <span className="aside">
            {holdings.length} 檔
            {/* 市值、未實現、最近交易日 sit on the 持股 tile beside the total (大膽版); the total return stays here */}
            <span className={`trend-line ${signClass(props.returnSign)}`}>
              總報酬 <Trend sign={props.returnSign} />
              <Money className="num" value={props.totalReturn} />
              {props.totalReturnPct && <span className="num">（{props.totalReturnPct}）</span>}
            </span>
            {props.xirr && <span className="num">年化 {props.xirr}</span>}
          </span>
        )}
      </header>
      {holdings.length > 0 && (
        <div className="table holdings-t" ref={table} style={pages > 1 ? { minHeight: fullHeight } : undefined}>
          <div className="thead">
            <span>名稱</span>
            <span className="spark-col">近一個月</span>
            {COLUMNS.map(([key, label, cls]) => {
              const on = sort.key === key;
              return (
                <button
                  key={key}
                  type="button"
                  className={`sort ${on ? 'on' : ''} ${cls}`}
                  aria-label={`依${label}排序${on ? (sort.desc ? '，目前由大到小' : '，目前由小到大') : ''}`}
                  onClick={() => sortBy(key)}
                >
                  {label}
                  <i aria-hidden>{on ? (sort.desc ? '▾' : '▴') : ''}</i>
                </button>
              );
            })}
          </div>
          {shown.map(h => {
            const isOpen = open === h.symbol;
            const tick = ticks.get(h.symbol) ?? 0;
            const month = h.spark.length > 1 ? h.spark[h.spark.length - 1] / h.spark[0] - 1 : 0;
            return (
              <div key={h.symbol} data-symbol={h.symbol}>
                <button type="button" className="trow" aria-expanded={isOpen} onClick={() => setOpen(isOpen ? null : h.symbol)}>
                  <span className="cell">
                    <span className="main">
                      <span className="code" style={{ '--t': marketTone(h.currency) } as React.CSSProperties}>
                        {h.symbol}
                      </span>
                      <span className="ellipsis">{h.name}</span>
                    </span>
                    <span className="sub weight-line">
                      <span className="meter" aria-hidden style={{ '--t': marketTone(h.currency) } as React.CSSProperties}>
                        <span style={{ width: `${Math.min(h.weight / top, 1) * 100}%` }} />
                      </span>
                      佔總資產 {Math.round(h.weight * 100)}%
                    </span>
                  </span>
                  <span className={`spark-col ${signClass(month)}`}>
                    {h.spark.length > 1 ? (
                      <Sparkline values={h.spark} label={`近一個月 ${month < 0 ? '−' : '+'}${Math.abs(month * 100).toFixed(1)}%`} />
                    ) : (
                      <span className="muted small">—</span>
                    )}
                  </span>
                  <span className={`cell r price ${tick ? `tick ${signClass(tick)}` : ''}`}>
                    {h.close ? <RollingMoney id={`px:${h.symbol}`} value={h.close} className="num ink" settled open /> : <span className="num">—</span>}
                    {h.day_pct && (
                      <span className={`sub num trend-line ${signClass(h.day_sign)}`}>
                        <Trend sign={h.day_sign} />
                        {h.day_pct}
                      </span>
                    )}
                  </span>
                  <span className="cell r hide-sm">
                    <RollingMoney id={`val:${h.symbol}`} value={h.value_twd} className="num" settled />
                    <span className="sub num">{h.qty} 股</span>
                  </span>
                  <span className={`cell r ${signClass(h.sign)}`}>
                    <span className="trend-line">
                      <Trend sign={h.sign} />
                      <RollingMoney id={`pnl:${h.symbol}`} value={h.unrealized} className="num" settled />
                    </span>
                    <span className="sub num" style={{ color: 'inherit' }}>
                      {h.unrealized_pct}
                    </span>
                  </span>
                </button>
                <Collapse open={isOpen}>
                  <div className="detail">
                    <dl className="facts">
                      <div>
                        <dt>平均成本{h.cost_currency !== h.currency ? `（${h.cost_currency}，含換匯）` : ''}</dt>
                        <dd className="num">{h.avg_cost}</dd>
                      </div>
                      <div>
                        <dt>收盤日</dt>
                        <dd>{h.close_date ?? '—'}</dd>
                      </div>
                      <div>
                        <dt>最近交易日漲跌</dt>
                        <dd className={`num trend-line ${signClass(h.day_sign)}`}>
                          <Trend sign={h.day_sign} />
                          <Money value={h.day_change} />
                        </dd>
                      </div>
                      {h.currency !== 'TWD' && (
                        <div>
                          <dt>市值（{h.currency}）</dt>
                          <dd className="num">
                            <Money value={h.value} />
                          </dd>
                        </div>
                      )}
                      {h.realized && (
                        <div>
                          <dt>已實現</dt>
                          <dd className="num">
                            <Money value={h.realized} />
                          </dd>
                        </div>
                      )}
                      {h.dividends && (
                        <div>
                          <dt>累計股利</dt>
                          <dd className="num">
                            <Money value={h.dividends} />
                          </dd>
                        </div>
                      )}
                      {h.dividends_ttm && (
                        <div>
                          <dt>近 12 個月股利</dt>
                          <dd className="num">
                            <Money value={h.dividends_ttm} />
                            {h.yield_on_cost && <span className="muted">（成本殖利率 {h.yield_on_cost}）</span>}
                          </dd>
                        </div>
                      )}
                      {h.xirr && (
                        <div>
                          <dt>年化報酬</dt>
                          <dd className="num">{h.xirr}</dd>
                        </div>
                      )}
                      {h.dca && <DcaFacts dca={h.dca} />}
                      <div>
                        <dt>帳戶</dt>
                        <dd>{h.accounts.join('、')}</dd>
                      </div>
                    </dl>
                    <p className="note">未實現損益已扣除預估的賣出手續費和證交稅。點交易可以修改。</p>
                    <NoteBlock symbol={h.symbol} name={h.name} today={props.today} />
                    <FundamentalsBlock symbol={h.symbol} />
                    <div className="table tx-t">
                      {txsOf(h.tx_ids).map(t => (
                        <TxLine key={t.id} t={t} onEdit={onEdit} />
                      ))}
                    </div>
                  </div>
                </Collapse>
              </div>
            );
          })}
        </div>
      )}

      {pages > 1 && (
        <div className="pager">
          <button type="button" className="quiet" aria-label="上一頁" disabled={at === 0} onClick={() => turn(at - 1)}>
            ‹
          </button>
          <span className="num">
            {at * PAGE + 1}–{at * PAGE + shown.length}　/　{holdings.length} 檔
          </span>
          <button type="button" className="quiet" aria-label="下一頁" disabled={at === pages - 1} onClick={() => turn(at + 1)}>
            ›
          </button>
        </div>
      )}

      {closed.length > 0 && (
        <>
          <button type="button" className="quiet toggle" aria-expanded={showClosed} onClick={() => setShowClosed(!showClosed)}>
            {showClosed ? '收起已出清' : `已出清 ${closed.length} 檔`}
          </button>
          <Collapse open={showClosed}>
            <div className="table closed-t">
              <div className="thead" aria-hidden>
                <span>名稱</span>
                <span>股利</span>
                <span>已實現損益</span>
              </div>
              {closed.map(c => (
                <div key={c.symbol} className="trow">
                  <span className="cell">
                    <span className="main">
                      <span className="code">{c.symbol}</span>
                      <span className="ellipsis">{c.name}</span>
                    </span>
                  </span>
                  <span className="cell r">
                    <Money className="num" value={c.dividends ?? '—'} />
                  </span>
                  <span className={`cell r ${signClass(c.sign)}`}>
                    <span className="trend-line">
                      <Trend sign={c.sign} />
                      <Money className="num" value={c.realized} />
                    </span>
                  </span>
                </div>
              ))}
            </div>
          </Collapse>
        </>
      )}
    </section>
  );
}

/** Ticker chips and weight bars take the market's colour: 台股 indigo, 美股 sky, others plum. */
const marketTone = (currency: string) => (currency === 'TWD' ? 'var(--tone-indigo)' : currency === 'USD' ? 'var(--tone-sky)' : 'var(--tone-plum)');

const md = (d: string) => `${Number(d.slice(5, 7))}/${Number(d.slice(8))}`;

/** A holding's 定期定額: each rule, then what its buys add up to. */
function DcaFacts({ dca }: { dca: HoldingDca }) {
  return (
    <>
      {dca.rules.map(r => (
        <Fragment key={r.id}>
          <div>
            <dt>定期定額</dt>
            <dd>
              <span className="num">
                {r.freq_label} <Money value={r.amount} />
              </span>
              {!r.active && <span className="rec-tag">暫停中</span>}
              {r.error && (
                <span className="rec-tag warn" title={r.error}>
                  記不進去
                </span>
              )}
            </dd>
          </div>
          {r.next_date && (
            <div>
              <dt>下次扣款</dt>
              <dd className="num">{md(r.next_date)}</dd>
            </div>
          )}
        </Fragment>
      ))}
      {dca.count > 0 && (
        <>
          <div>
            <dt>已扣款</dt>
            <dd className="num">
              {dca.count} 次{dca.first_date && <span className="muted">（從 {dca.first_date.slice(0, 7)}）</span>}
            </dd>
          </div>
          <div>
            <dt>定額累計投入</dt>
            <dd className="num">
              <Money value={dca.invested} />
            </dd>
          </div>
          <div>
            <dt>定額平均買進價</dt>
            <dd className="num">{dca.avg_price}</dd>
          </div>
        </>
      )}
    </>
  );
}
