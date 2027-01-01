import { useEffect, useState } from 'react';
import { api } from '../api';
import { mailMessage } from '../lib/appleMail';
import { chosen as chosenOf, followAccounts, type Pick, pickCategory, problemText, rowsOf, worthShowing } from '../lib/cardInbox';
import { categoryTree } from '../lib/categories';
import { Money } from '../lib/privacy';
import type { CardItem, CardMail, State } from '../types';
import { HelpTip } from './Panels';

export type Say = (text: string, ok?: boolean, action?: { label: string; run(): void }) => void;
type Result = { ok: true; card_mail: CardMail } | { ok: false; error: string };

/** The card charges read from the mail; read again whenever the page's state is. */
export function useCardMail(state: State) {
  const [report, setReport] = useState<CardMail | null>(null);
  useEffect(() => {
    let live = true;
    void api.cardMail().then(r => live && r.ok && setReport(r.card_mail));
    return () => {
      live = false;
    };
  }, [state]);
  return [report, setReport] as const;
}

/** A new state makes everything on screen read its own part again. */
async function reload(onState: (s: State) => void) {
  const r = await api.state();
  if (r.ok) onState(r.state);
}

/** 待確認刷卡, on top of 收支: nothing is recorded until 記錄 is pressed. Not there when it has nothing to say. */
export function CardInbox({ state, onState, onSay, onSettings }: { state: State; onState(s: State): void; onSay: Say; onSettings(): void }) {
  const [report, setReport] = useCardMail(state);
  const [allPicks, setPicks] = useState<Record<number, Pick>>({});
  const [busy, setBusy] = useState(false);
  if (!report || !worthShowing(report)) return null;

  const picks = followAccounts(allPicks, report.items); // here, so that it holds for however the list was read again
  if (picks !== allPicks) setPicks(picks);
  const rows = rowsOf(report.items, picks);
  const chosen = chosenOf(rows);
  const cats = categoryTree(state.categories, 'expense').rows.map(r => r.c).filter(c => !c.archived);
  const forget = (ids: number[]) => setPicks(all => Object.fromEntries(Object.entries(all).filter(([id]) => !ids.includes(Number(id)))));
  const pick = (id: number, p: Pick) => setPicks(all => ({ ...all, [id]: { ...all[id], ...p } }));

  async function run(call: Promise<Result>): Promise<boolean> {
    setBusy(true);
    try {
      const r = await call;
      if (r.ok) setReport(r.card_mail);
      else onSay(r.error, false);
      return r.ok;
    } finally {
      setBusy(false);
    }
  }

  async function record() {
    setBusy(true);
    try {
      const r = await api.recordCardCharges(chosen);
      if (!r.ok) {
        onSay(r.error, false);
        const now = await api.cardMail(); // the list may be what changed
        if (now.ok) setReport(now.card_mail);
        return;
      }
      setReport(r.card_mail);
      forget(chosen.map(c => c.id)); // should one come back, it starts afresh
      onState(r.state);
      onSay(`已記錄 ${r.recorded} 筆`);
    } finally {
      setBusy(false);
    }
  }

  async function skip(items: CardItem[]) {
    const ids = items.map(i => i.id);
    if (!(await run(api.skipCardCharges(ids)))) return;
    forget(ids);
    const restore = async () => {
      const r = await api.restoreCardCharges(ids);
      if (!r.ok) return onSay(r.error, false);
      await reload(onState); // by then another view may have been opened and closed
    };
    onSay(`已略過 ${ids.length} 筆`, true, { label: '復原', run: () => void restore() });
  }

  return (
    <section className="card span-12" aria-labelledby="inbox-h">
      <header className="card-head">
        <span className="inbox-head">
          <h2 id="inbox-h">待確認刷卡</h2>
          <HelpTip label="待確認刷卡說明">
            從「郵件」的刷卡通知讀來的，勾選後按「記錄」才會記成支出。沒選分類的不能勾。
            <b>金額</b>
            通知上是刷卡當時的金額，海外消費可能和帳單不同。
            <b>可能已記過</b>
            同一張卡、前後一天內已經有同金額的支出。
            <b>可能重複</b>
            兩封信有同一時間、同金額的刷卡，可能是同一筆。
            <b>可能有退款</b>
            同一筆刷卡另外有退款通知。退款不能從這裡記，請自己記。
            <b>略過</b>
            略過的在「設定 → 刷卡帶入」可以復原。刪掉已記錄的那筆支出，刷卡會回到這裡。
          </HelpTip>
        </span>
        {rows.length > 0 && (
          <span className="aside">
            {rows.length} 筆
            <button type="button" className="quiet" disabled={busy} onClick={() => void skip(report.items)}>
              全部略過
            </button>
          </span>
        )}
      </header>
      {report.status && report.status !== 'ok' && <p className="message bad">{mailMessage({ status: report.status }).text}</p>}
      {report.problems.map(p => (
        <p key={`${p.bank}-${p.status}`} className="message bad inbox-line">
          {problemText(p)}
          <button type="button" className="quiet" disabled={busy} onClick={() => void run(api.dismissCardMailProblems(p.status, p.refs))}>
            知道了
          </button>
        </p>
      ))}
      {report.unlinked.map(u => (
        <p key={`${u.bank}-${u.last4}`} className="message inbox-line">
          <span>
            {u.bank} <span className="num">{u.last4}</span> 有 {u.count} 筆刷卡，還沒選信用卡帳戶。
          </span>
          <button type="button" className="quiet" onClick={onSettings}>
            去設定
          </button>
        </p>
      ))}
      {rows.length > 0 && (
        <>
          <div className="table inbox-t">
            {rows.map(({ item, category, ready, checked }) => (
              <div key={item.id} className="trow">
                <input
                  type="checkbox"
                  aria-label={`記錄 ${item.date} ${item.name}`}
                  checked={checked}
                  disabled={busy || !ready}
                  title={!ready && !item.blocked ? '先選分類' : undefined}
                  onChange={e => pick(item.id, { checked: e.target.checked })}
                />
                <span className="num muted">{`${Number(item.date.slice(5, 7))}/${Number(item.date.slice(8))}`}</span>
                <span className="inbox-name">
                  <span className="inbox-shop">{item.name}</span>
                  <span className="muted small">{item.account}</span>
                  {item.blocked && <span className="rec-tag warn">{item.blocked}</span>}
                  {item.tags.map(t => (
                    <span key={t.text} className={`rec-tag ${t.warn ? 'warn' : ''}`}>
                      {t.text}
                    </span>
                  ))}
                </span>
                {item.blocked ? (
                  <span />
                ) : (
                  <select
                    aria-label={`${item.name}的分類`}
                    value={category ?? ''}
                    disabled={busy}
                    onChange={e => pick(item.id, pickCategory(item, picks[item.id], e.target.value ? Number(e.target.value) : null))}
                  >
                    <option value="">選分類</option>
                    {cats.map(c => (
                      <option key={c.id} value={c.id}>
                        {c.parent_id == null ? c.name : `　${c.name}`}
                      </option>
                    ))}
                  </select>
                )}
                <Money className="num r" value={item.amount} />
                <button type="button" className="quiet" disabled={busy} aria-label={`略過 ${item.name}`} onClick={() => void skip([item])}>
                  略過
                </button>
              </div>
            ))}
          </div>
          <div className="actions inbox-actions">
            <button type="button" className="primary" disabled={busy || chosen.length === 0} onClick={() => void record()}>
              記錄 {chosen.length} 筆
            </button>
          </div>
        </>
      )}
    </section>
  );
}

/** 設定 → 刷卡帶入: the switch, which account each card is, from when, and what was skipped. */
export function CardMailSettings({ state, onState }: { state: State; onState(s: State): void }) {
  const [report, setReport] = useCardMail(state);
  const [error, setError] = useState<string | null>(null);
  const [showSkipped, setShowSkipped] = useState(false);
  const [last4, setLast4] = useState('');
  const [bank, setBank] = useState('');
  if (!report) return null;
  const accounts = state.accounts.filter(a => a.type === 'credit' && a.currency === 'TWD' && !a.archived);

  async function run(call: Promise<Result>): Promise<boolean> {
    const r = await call;
    setError(r.ok ? null : r.error);
    if (r.ok) {
      setReport(r.card_mail);
      await reload(onState); // 收支 is open underneath
    }
    return r.ok;
  }
  const add = async () => {
    if (await run(api.addCardNumber(bank || report.banks[0].code, last4.trim()))) setLast4('');
  };
  const failed = report.status && report.status !== 'ok' ? mailMessage({ status: report.status }).text : null;

  return (
    <div className="inline-form card-mail">
      <span className="field-head">
        刷卡帶入
        <HelpTip label="刷卡帶入說明">
          每 5 分鐘從「郵件」讀刷卡通知，列在「收支」最上面，你確認後才記成支出。目前支援：{report.banks.map(b => b.name).join('、')}。不會更動信件，也不會連網。
          <b>開始日期</b>
          這天之前刷的不列出，預設是打開這個功能的當月 1 日。改早之前先確認那些消費沒有用帳單總額記過。最多讀最近 90 天的信。
          <b>權限</b>
          需要「系統設定 → 隱私權與安全性 → 完全取用磁碟」，說明見下面的「Apple Mail」。
        </HelpTip>
      </span>
      <div className="form">
        <label className="check">
          <input type="checkbox" checked={report.enabled} onChange={e => void run(api.setCardMail(e.target.checked))} />
          從「郵件」帶入刷卡通知
        </label>
      </div>
      {report.enabled && (
        <>
          <p className={`message ${failed ? 'bad' : 'muted small'}`} role="status">
            {failed ?? (report.read_at ? `上次讀取 ${report.read_at}` : '讀取中…')}
          </p>
          {report.cards.length > 0 && (
            <div className="table card-mail-t">
              <div className="thead">
                <span>卡號後 4 碼</span>
                <span>記到</span>
                <span>開始日期</span>
              </div>
              {report.cards.map(c => (
                <div key={`${c.bank}-${c.last4}`} className="trow">
                  <span>
                    {c.bank_name} <span className="num">{c.last4}</span>
                  </span>
                  <select
                    aria-label={`${c.bank_name} ${c.last4} 記到哪個帳戶`}
                    value={c.ignored ? 'ignore' : accounts.some(a => a.id === c.account_id) ? String(c.account_id) : ''}
                    onChange={e => {
                      const v = e.target.value;
                      void run(api.saveCardNumber(c.bank, c.last4, v && v !== 'ignore' ? Number(v) : null, null, v === 'ignore'));
                    }}
                  >
                    <option value="">選信用卡帳戶</option>
                    {accounts.map(a => (
                      <option key={a.id} value={a.id}>
                        {a.name}
                      </option>
                    ))}
                    <option value="ignore">不帶入</option>
                  </select>
                  <input
                    key={c.start}
                    type="date"
                    aria-label={`${c.bank_name} ${c.last4} 開始日期`}
                    defaultValue={c.start}
                    onBlur={async e => {
                      const input = e.target;
                      if (input.value === c.start) return;
                      if (!input.value || !(await run(api.saveCardNumber(c.bank, c.last4, c.account_id, input.value, c.ignored)))) input.value = c.start;
                    }}
                  />
                </div>
              ))}
            </div>
          )}
          <div className="card-mail-add">
            {report.banks.length > 1 && (
              <select aria-label="銀行" value={bank || report.banks[0].code} onChange={e => setBank(e.target.value)}>
                {report.banks.map(b => (
                  <option key={b.code} value={b.code}>
                    {b.name}
                  </option>
                ))}
              </select>
            )}
            <input
              className="num"
              value={last4}
              inputMode="numeric"
              maxLength={4}
              placeholder="＋ 卡號後 4 碼"
              aria-label="新增卡號後 4 碼"
              onChange={e => setLast4(e.target.value)}
              onKeyDown={e => e.key === 'Enter' && void add()}
            />
            {last4.trim() && (
              <button type="button" className="quiet" onClick={() => void add()}>
                新增
              </button>
            )}
          </div>
          {report.skipped.length > 0 && (
            <button type="button" className="quiet" aria-expanded={showSkipped} onClick={() => setShowSkipped(!showSkipped)}>
              {showSkipped ? '▾' : '▸'} 已略過 {report.skipped.length} 筆
            </button>
          )}
          {showSkipped && report.skipped.length > 0 && (
            <div className="table skipped-t">
              {report.skipped.map(i => (
                <div key={i.id} className="trow">
                  <span className="num muted">{`${Number(i.date.slice(5, 7))}/${Number(i.date.slice(8))}`}</span>
                  <span className="ellipsis">{i.name}</span>
                  <Money className="num r" value={i.amount} />
                  <button type="button" className="quiet" aria-label={`復原 ${i.name}`} onClick={() => void run(api.restoreCardCharges([i.id]))}>
                    復原
                  </button>
                </div>
              ))}
            </div>
          )}
        </>
      )}
      {error && <p className="message bad">{error}</p>}
    </div>
  );
}
