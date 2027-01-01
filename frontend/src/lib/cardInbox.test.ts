import { describe, expect, it } from 'vitest';
import type { CardItem, CardMail } from '../types';
import { chosen, days, followAccounts, pickCategory, problemText, rowsOf, worthShowing } from './cardInbox';

const item = (x: Partial<CardItem> = {}): CardItem => ({ id: 1, date: '2026-12-29', name: 'SHOP', account: '卡', account_id: 3, amount: '210', category_id: 5, blocked: null, tags: [], checked: true, ...x });
const doubt = { tags: [{ text: '可能已記過', warn: true }], checked: false };
const only = (i: CardItem, picks = {}) => rowsOf([i], picks)[0];

describe('rowsOf', () => {
  it('starts from what the app suggests', () => {
    expect(only(item())).toMatchObject({ category: 5, checked: true, ready: true });
    expect(only(item(doubt))).toMatchObject({ category: 5, checked: false, ready: true });
  });
  it('cannot be ticked without a category', () => expect(only(item({ category_id: null, checked: false }), { 1: { checked: true } })).toMatchObject({ checked: false, ready: false }));
  it('cannot be ticked when blocked', () => expect(only(item({ blocked: '退款' }), { 1: { checked: true, category: 5 } })).toMatchObject({ checked: false, ready: false }));
  it('keeps a choice when the list is read again', () => expect(only(item(), { 1: { checked: false } }).checked).toBe(false));
});

describe('chosen', () => {
  it('sends the account that was on screen', () => {
    const rows = rowsOf([item(), item({ id: 2, account_id: 4 }), item({ id: 3, checked: false })], { 2: { category: 9 } });
    expect(chosen(rows)).toEqual([
      { id: 1, category_id: 5, account_id: 3 },
      { id: 2, category_id: 9, account_id: 4 },
    ]);
  });
});

describe('followAccounts', () => {
  const sent = (items: CardItem[], picks: ReturnType<typeof followAccounts>) => chosen(rowsOf(items, picks));
  const before = [item({ checked: false }), item({ id: 2 }), item({ id: 3, account_id: 8 })];
  const after = before.map(i => (i.account_id === 3 ? { ...i, account: '另一卡', account_id: 4, checked: true } : i));
  const byHand = () => ({ ...followAccounts({}, before), 1: { ...followAccounts({}, before)[1], checked: true, category: 7 } });

  it('leaves everything as it is while the accounts stay', () => {
    const picks = byHand();
    expect(followAccounts(picks, before)).toBe(picks);
    expect(sent(before, picks).map(p => p.id)).toEqual([1, 2, 3]);
  });
  it('unticks what goes to another account now, suggested or ticked by hand, and keeps the category', () => {
    const picks = followAccounts(byHand(), after); // the list was read again in the background
    expect(sent(after, picks)).toEqual([{ id: 3, category_id: 5, account_id: 8 }]);
    expect(rowsOf(after, picks)[0]).toMatchObject({ category: 7, checked: false, ready: true });
  });
  it('the same after a refusal: pressing again sends nothing that moved', () => {
    const picks = byHand();
    expect(sent(before, picks)[0].account_id).toBe(3); // refused, then the list is fetched
    const now = followAccounts(picks, after);
    expect(sent(after, now).map(p => p.id)).toEqual([3]);
    expect(sent(after, followAccounts(now, after)).map(p => p.id)).toEqual([3]); // and it stays so
  });
  it('can be ticked again, and only by ticking', () => {
    const now = followAccounts(byHand(), after);
    expect(sent(after, { ...now, 1: { ...now[1], ...pickCategory(after[0], now[1], 9) } }).map(p => p.id)).toEqual([3]);
    const again = { ...now, 1: { ...now[1], checked: true } };
    expect(sent(after, followAccounts(again, after))[0]).toEqual({ id: 1, category_id: 7, account_id: 4 });
  });
  it('remembers the account of a row that was away for a while', () => {
    const away = followAccounts(byHand(), [before[2]]);
    expect(sent(after, followAccounts(away, after)).map(p => p.id)).toEqual([3]);
  });
});

describe('pickCategory', () => {
  const none = item({ category_id: null, checked: false });
  it('ticks the row', () => expect(only(none, { 1: pickCategory(none, undefined, 7) })).toMatchObject({ category: 7, checked: true }));
  it('leaves a doubtful row as it is', () => {
    const i = item({ ...doubt, category_id: null });
    expect(only(i, { 1: pickCategory(i, undefined, 7) })).toMatchObject({ category: 7, checked: false });
    expect(only(i, { 1: pickCategory(i, { checked: true, category: 6 }, 7) }).checked).toBe(true);
  });
  it('leaves a row unticked by hand as it is', () => expect(only(item(), { 1: pickCategory(item(), { checked: false }, 7) }).checked).toBe(false));
  it('unticks when cleared', () => expect(only(item(), { 1: pickCategory(item(), undefined, null) })).toMatchObject({ category: null, checked: false }));
});

describe('messages', () => {
  it('lists a few days', () => {
    expect(days(['2026-12-01'])).toBe('12/1');
    expect(days(['2026-12-01', '2026-12-02', '2026-12-03', '2026-12-04'])).toBe('12/1、12/2、12/3 等 4 封');
  });
  it('names the bank', () => {
    for (const status of ['unreadable', 'partial', 'failed'] as const) expect(problemText({ bank: 'x', bank_name: '範例銀行', status, refs: [], days: ['2026-12-30'] })).toContain('範例銀行 12/30 的');
  });
  it('says what to do about each', () => {
    const text = (status: 'unreadable' | 'partial' | 'failed') => problemText({ bank: 'x', bank_name: 'x', status, refs: [], days: [] });
    expect(text('partial')).toContain('還沒下載完整');
    expect(text('failed')).toContain('檔案讀不到');
    expect(text('unreadable')).toContain('讀不懂');
  });
});

describe('worthShowing', () => {
  const r: CardMail = { enabled: true, status: 'ok', read_at: null, banks: [], items: [], skipped: [item()], unlinked: [], problems: [], cards: [] };
  it('hides an empty list', () => {
    expect(worthShowing(r)).toBe(false);
    expect(worthShowing({ ...r, status: null })).toBe(false);
    expect(worthShowing({ ...r, enabled: false, status: 'denied' })).toBe(false);
  });
  it('shows charges, unknown cards and anything that went wrong', () => {
    expect(worthShowing({ ...r, items: [item()] })).toBe(true);
    expect(worthShowing({ ...r, unlinked: [{ bank: 'x', last4: '1234', count: 1 }] })).toBe(true);
    expect(worthShowing({ ...r, problems: [{ bank: 'x', bank_name: 'x', status: 'partial', refs: [], days: [] }] })).toBe(true);
    expect(worthShowing({ ...r, status: 'denied' })).toBe(true);
  });
});
