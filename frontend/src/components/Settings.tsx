import { type ReactNode, useEffect, useId, useReducer, useRef, useState } from 'react';
import { api } from '../api';
import { checkMail } from '../lib/appleMail';
import { Money } from '../lib/privacy';
import { Saver, saveStart } from '../lib/saving';
import { attempt, cardMailLine, type Retry, showsCardMonth, unread } from '../lib/settings';
import type { Alerts, CardMail, Settings, State } from '../types';
import { reload, type Say, useCardMail } from './CardInbox';
import { HelpTip, Sheet } from './Panels';

type Fail = { ok: false; error: string };
type AlertSettings = Alerts['settings'];
/** Sends a change of 刷卡帶入, in its turn (Saver); whether it was accepted. */
type SendMail = (call: () => Promise<{ ok: true; card_mail: CardMail } | Fail>) => Promise<boolean>;

/** 設定 (DESIGN.md): three switches and the cards' accounts; the rest is under 進階. */
export function SettingsPanel({ state, onState, onSay, onClose }: { state: State; onState(s: State): void; onSay: Say; onClose(): void }) {
  const [, redraw] = useReducer((n: number) => n + 1, 0);
  const [saver] = useState(() => new Saver(redraw));
  const [alerts, setAlerts] = useState<AlertSettings | null>(null);
  const [report, setReport, mailError] = useCardMail(state);
  const [msg, setMsg] = useState<{ text: string; bad?: boolean } | null>(null);
  const [open, setOpen] = useState(false);
  const [number, setNumber] = useState({ bank: '', last4: '' }); // here, so that closing 進階 keeps it
  const advancedId = useId();

  const alive = useRef(false);
  const failed = useRef<{ text: string; at: number } | null>(null); // the last one shown here
  useEffect(() => {
    alive.current = true;
    void attempt(api.alerts).then(r => {
      if (!alive.current) return;
      if (r.ok) setAlerts(r.alerts.settings);
      else setMsg({ text: r.error, bad: true });
    });
    return () => {
      alive.current = false;
      const text = unread(failed.current, Date.now());
      if (text) onSay(text, false);
    };
  }, [onSay]);

  /** Says how it went; null when it failed. */
  async function ask<T extends { ok: true }>(call: () => Promise<T | Fail>, done: (r: T) => string = () => '已儲存'): Promise<T | null> {
    const r = await attempt(call);
    failed.current = null;
    if (r.ok) {
      if (alive.current) setMsg({ text: done(r) });
      return r;
    }
    if (alive.current) {
      failed.current = { text: r.error, at: Date.now() };
      setMsg({ text: r.error, bad: true });
    } else onSay(r.error, false); // the field was saved by closing 設定
    return null;
  }

  const shown = <K extends keyof Settings>(key: K) => saver.shown(key, state.settings[key]);
  const save = <K extends keyof Settings>(key: K, value: Settings[K]) =>
    saver.save(key, state.settings[key], value, async v => {
      const r = await ask(() => api.saveSettings({ [key]: v }));
      if (r) onState(r.state);
      return r !== null;
    });

  async function sendAlerts(values: Partial<AlertSettings>) {
    const r = await ask(() => api.saveAlertSettings(values));
    if (r) setAlerts(r.alerts.settings);
    return r !== null;
  }

  const sendMail: SendMail = async call => {
    const r = await ask(call);
    if (!r) return false;
    setReport(r.card_mail);
    await reload(onState); // 收支 is open underneath
    return true;
  };

  const exported = (r: { path: string }) => `已存到：${r.path}`;
  return (
    <Sheet title="設定" onClose={onClose}>
      <div className="form">
        <div className="set-row">
          <label className="check">
            <input type="checkbox" checked={shown('privacy_lock') !== '0'} onChange={e => void save('privacy_lock', e.target.checked ? '1' : '0')} />
            開啟時隱藏金額
          </label>
          <HelpTip label="隱藏金額說明">
            每次開啟都先隱藏金額，按「顯示金額」（⌘⇧H）要用 Touch ID 或 Mac 的登入密碼。切到別的 app 超過 1 分鐘、縮到 Dock、螢幕鎖定或睡眠時會再隱藏。這只是防旁人看到畫面，資料庫本身沒有加密。
          </HelpTip>
        </div>
        <label className="check">
          <input type="checkbox" disabled={!alerts} {...saver.toggle('notify', alerts?.notify ?? false, notify => sendAlerts({ notify }))} />
          有新提醒時跳系統通知
        </label>
        <CardMailSwitch state={state} report={report} error={mailError} onReport={setReport} saver={saver} send={sendMail} />
      </div>

      <div className="inline-form">
        <button type="button" className="quiet" aria-expanded={open} aria-controls={open ? advancedId : undefined} onClick={() => setOpen(!open)}>
          <span aria-hidden>{open ? '▾' : '▸'}</span> 進階
        </button>
        {open && (
          <div id={advancedId}>
            <section className="set-sec">
              <h3>顯示與計算</h3>
              <div className="form">
                <label>
                  漲跌顏色
                  <select value={shown('up_color')} onChange={e => void save('up_color', e.target.value as Settings['up_color'])}>
                    <option value="red">漲紅跌綠</option>
                    <option value="green">漲綠跌紅</option>
                  </select>
                </label>
                <div className="set-field">
                  <div className="set-row">
                    <label htmlFor="set-fx">外幣換算台幣用</label>
                    <HelpTip label="外幣換算說明">
                      銀行買進價是現在把外幣換回台幣實際拿到的價格。換外幣時沒填匯率，會用國泰的即期賣出價。
                    </HelpTip>
                  </div>
                  <select
                    id="set-fx"
                    value={shown('fx_source')}
                    onChange={async e => {
                      if (await save('fx_source', e.target.value as Settings['fx_source'])) await attempt(api.refresh); // fetch the chosen rates now
                    }}
                  >
                    <option value="cathay">國泰世華 即期買進（跟國泰 App 一樣）</option>
                    <option value="market">市場中間價（Yahoo）</option>
                  </select>
                </div>
                {showsCardMonth(state.accounts) && (
                  <div className="set-row">
                    <label className="check">
                      <input type="checkbox" checked={shown('card_month') === 'statement'} onChange={e => void save('card_month', e.target.checked ? 'statement' : 'date')} />
                      信用卡支出依帳單月份計
                    </label>
                    <HelpTip label="帳單月份說明">
                      有設結帳日的信用卡，結帳日之後刷的算進下個月的收支和預算（例如結帳日 29 號，10/30 刷的算 11 月）。交易日期照實記，帳單金額、帳戶餘額不受影響。沒設結帳日的卡照刷卡日算。
                    </HelpTip>
                  </div>
                )}
              </div>
            </section>

            {alerts && (
              <section className="set-sec">
                <h3>提醒條件</h3>
                <div className="form thresholds">
                  <Threshold label="單日漲跌超過" unit="%" id="day_pct" saved={alerts.day_pct} saver={saver} send={v => sendAlerts({ day_pct: v })} />
                  <Threshold label="一週漲跌超過" unit="%" id="week_pct" saved={alerts.week_pct} saver={saver} send={v => sendAlerts({ week_pct: v })} />
                  <Threshold label="匯率單日漲跌超過" unit="%" id="fx_pct" saved={alerts.fx_pct} saver={saver} send={v => sendAlerts({ fx_pct: v })} />
                  <Threshold label="卡費提前" unit="天" id="card_days" saved={alerts.card_days} saver={saver} send={v => sendAlerts({ card_days: v })} />
                  <label className="check">
                    <input type="checkbox" {...saver.toggle('watchlist', alerts.watchlist, watchlist => sendAlerts({ watchlist }))} />
                    自選股也提醒
                  </label>
                </div>
              </section>
            )}

            {report?.enabled && <CardMailDetails report={report} number={number} onNumber={setNumber} saver={saver} send={sendMail} />}

            <section className="set-sec">
              <div className="set-row">
                <h3>匯出與備份</h3>
                <HelpTip label="匯出與備份說明">
                  CSV 和備份存到「下載」。「複製持倉」複製的是一行 /portfolio-review 指令，貼到 Claude Code 的 ai-berkshire 資料夾執行。
                </HelpTip>
              </div>
              <div className="actions">
                <button type="button" className="chip" onClick={() => void saver.queue(() => ask(api.exportCsv, exported))}>
                  匯出交易 CSV
                </button>
                <button type="button" className="chip" onClick={() => void saver.queue(() => ask(api.backup, exported))}>
                  備份資料庫
                </button>
                <button type="button" className="chip" onClick={() => void saver.queue(() => ask(api.copyHoldings, r => `已複製：${r.text}`))}>
                  複製持倉（給 ai-berkshire）
                </button>
              </div>
            </section>
          </div>
        )}
      </div>
      <div className="set-msg" aria-live="polite">
        {msg && <p className={`message ${msg.bad ? 'bad' : 'muted'}`}>{msg.text}</p>}
      </div>
    </Sheet>
  );
}

/** A field saved on leaving it, also when that is by closing what it is in. */
function useSaved(saver: Saver, key: string, saved: string, send: (v: string) => Promise<boolean>) {
  const [text, setText] = useState<string | null>(null); // while typing
  const typed = useRef<string | null>(null);
  const save = useRef<(v: string) => void>(null!);
  save.current = v => void saver.save(key, saved, v, send);
  const commit = () => {
    const v = typed.current;
    typed.current = null;
    setText(null);
    if (v !== null) save.current(v);
  };
  const last = useRef(commit);
  useEffect(() => () => last.current(), []);
  return {
    value: text ?? saver.shown(key, saved),
    onChange: (e: { target: { value: string } }) => {
      typed.current = e.target.value;
      setText(e.target.value);
    },
    onBlur: commit,
  };
}

function Threshold({ id, label, unit, saved, saver, send }: { id: string; label: string; unit: string; saved: string; saver: Saver; send(v: string): Promise<boolean> }) {
  const field = useSaved(saver, id, saved, send);
  return (
    <label>
      {label}
      <span className="unit-input">
        <input className="num" inputMode="decimal" {...field} />
        <span className="muted">{unit}</span>
      </span>
    </label>
  );
}

/** 刷卡帶入: the switch, whether the mail can be read, and which account each card is. */
function CardMailSwitch({
  state,
  report,
  error,
  onReport,
  saver,
  send,
}: {
  state: State;
  report: CardMail | null;
  error: string | null;
  onReport(r: CardMail): void;
  saver: Saver;
  send: SendMail;
}) {
  const [retry, setRetry] = useState<Retry>('idle');
  const status = report?.status;
  useEffect(() => setRetry('idle'), [status]); // the read after 再試一次 got there
  // It is read in the background, and the page only hears of it when something changed: look once more.
  const [waiting, setWaiting] = useState(false);
  useEffect(() => {
    if (!waiting) return;
    const t = setTimeout(async () => {
      const r = await attempt(api.cardMail);
      if (r.ok) onReport(r.card_mail);
      setRetry('slow');
      setWaiting(false);
    }, 10_000);
    return () => clearTimeout(t);
  }, [waiting, onReport]);

  async function again() {
    setRetry('reading');
    const found = await checkMail(api.checkAppleMail); // also starts reading the notices
    if (found.status === 'ok') setWaiting(true);
    else setRetry('again');
  }

  const accounts = state.accounts.filter(a => a.type === 'credit' && a.currency === 'TWD' && !a.archived);
  const line = report && cardMailLine(report, retry);
  return (
    <>
      <div className="set-row">
        <label className="check">
          <input type="checkbox" disabled={!report} {...saver.toggle('card_mail', report?.enabled ?? false, on => send(() => api.setCardMail(on)))} />
          從「郵件」帶入刷卡通知
        </label>
        <HelpTip label="刷卡帶入說明">
          每 5 分鐘從「郵件」讀刷卡通知，列在「收支」最上面，你確認後才記成支出。
          {report && `目前支援：${report.banks.map(b => b.name).join('、')}。`}不會更動信件，也不會連網。
          <b>權限</b>
          需要「系統設定 → 隱私權與安全性 → 完全取用磁碟」。這個權限不只郵件：依系統的說明，帳本可以讀取、更改、刪除和輸出這台 Mac 上的所有資料，包含其他帳號的。帳本只讀郵件；不需要時可以在同一個地方關掉。
        </HelpTip>
      </div>
      {!report && error && <p className="message bad">{error}</p>}
      {report && line && (
        <div className="card-mail">
          <p className={`message inbox-line ${line.bad ? 'bad' : 'muted small'}`}>
            <span role="status">{line.text}</span>
            {line.retry && (
              <button type="button" className="chip" disabled={retry === 'reading'} onClick={() => void again()}>
                再試一次
              </button>
            )}
          </p>
          {report.cards.length > 0 && (
            <div className="table card-mail-t">
              <div className="thead">
                <span>卡號後 4 碼</span>
                <span>記到</span>
              </div>
              {report.cards.map(c => {
                const key = `account ${c.bank} ${c.last4}`;
                const saved = c.ignored ? 'ignore' : accounts.some(a => a.id === c.account_id) ? String(c.account_id) : '';
                // The start date isn't sent: it stays what it is by then.
                const pick = (v: string) => send(() => api.saveCardNumber(c.bank, c.last4, v && v !== 'ignore' ? Number(v) : null, null, v === 'ignore'));
                return (
                  <div key={key} className="trow">
                    <CardName c={c} />
                    <select
                      aria-label={`${c.bank_name} ${c.last4} 記到哪個帳戶`}
                      value={saver.shown(key, saved)}
                      onChange={e => void saver.save(key, saved, e.target.value, pick)}
                    >
                      <option value="">選信用卡帳戶</option>
                      {accounts.map(a => (
                        <option key={a.id} value={a.id}>
                          {a.name}
                        </option>
                      ))}
                      <option value="ignore">不帶入</option>
                    </select>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}
    </>
  );
}

type Card = CardMail['cards'][number];

function CardName({ c }: { c: Card }): ReactNode {
  return (
    <span>
      {c.bank_name} <span className="num">{c.last4}</span>
    </span>
  );
}

function StartDate({ c, saver, send }: { c: Card; saver: Saver; send: SendMail }) {
  // Cleared, it goes back to what it was.
  const field = useSaved(saver, `start ${c.bank} ${c.last4}`, c.start, async v => v !== '' && send(() => saveStart(api, c, v)));
  return <input type="date" aria-label={`${c.bank_name} ${c.last4} 開始日期`} {...field} />;
}

/** 進階 → 刷卡帶入: from when each card counts, a card no mail has shown yet, and what was skipped. */
function CardMailDetails({
  report,
  number,
  onNumber,
  saver,
  send,
}: {
  report: CardMail;
  number: { bank: string; last4: string };
  onNumber(n: { bank: string; last4: string }): void;
  saver: Saver;
  send: SendMail;
}) {
  const [showSkipped, setShowSkipped] = useState(false);
  const bank = number.bank || report.banks[0].code;
  const add = async () => {
    if (await saver.queue(() => send(() => api.addCardNumber(bank, number.last4.trim())))) onNumber({ bank, last4: '' });
  };
  return (
    <section className="set-sec">
      <div className="set-row">
        <h3>刷卡帶入</h3>
        <HelpTip label="開始日期說明">
          <b>開始日期</b>
          這天之前刷的不列出，預設是打開這個功能的當月 1 日。改早之前先確認那些消費沒有用帳單總額記過。最多讀最近 90 天的信。
          <b>新增卡號</b>
          有刷卡通知的卡會自動出現，還沒有通知的可以先加。
        </HelpTip>
      </div>
      {report.cards.length > 0 && (
        <div className="table card-mail-t card-start-t">
          <div className="thead">
            <span>卡號後 4 碼</span>
            <span>開始日期</span>
          </div>
          {report.cards.map(c => (
            <div key={`${c.bank}-${c.last4}`} className="trow">
              <CardName c={c} />
              <StartDate c={c} saver={saver} send={send} />
            </div>
          ))}
        </div>
      )}
      <div className="card-mail-add">
        {report.banks.length > 1 && (
          <select aria-label="銀行" value={bank} onChange={e => onNumber({ ...number, bank: e.target.value })}>
            {report.banks.map(b => (
              <option key={b.code} value={b.code}>
                {b.name}
              </option>
            ))}
          </select>
        )}
        <input
          className="num"
          value={number.last4}
          inputMode="numeric"
          maxLength={4}
          placeholder="＋ 卡號後 4 碼"
          aria-label="新增卡號後 4 碼"
          onChange={e => onNumber({ ...number, last4: e.target.value })}
          onKeyDown={e => e.key === 'Enter' && void add()}
        />
        {number.last4.trim() && (
          <button type="button" className="quiet" onClick={() => void add()}>
            新增
          </button>
        )}
      </div>
      {report.skipped.length > 0 && (
        <button type="button" className="quiet" aria-expanded={showSkipped} onClick={() => setShowSkipped(!showSkipped)}>
          <span aria-hidden>{showSkipped ? '▾' : '▸'}</span> 已略過 {report.skipped.length} 筆
        </button>
      )}
      {showSkipped && report.skipped.length > 0 && (
        <div className="table skipped-t">
          {report.skipped.map(i => (
            <div key={i.id} className="trow">
              <span className="num muted">{`${Number(i.date.slice(5, 7))}/${Number(i.date.slice(8))}`}</span>
              <span className="ellipsis">{i.name}</span>
              <Money className="num r" value={i.amount} />
              <button type="button" className="quiet" aria-label={`復原 ${i.name}`} onClick={() => void saver.queue(() => send(() => api.restoreCardCharges([i.id])))}>
                復原
              </button>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
