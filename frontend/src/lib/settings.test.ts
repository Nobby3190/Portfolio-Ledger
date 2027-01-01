import { describe, expect, it } from 'vitest';
import type { CardMail } from '../types';
import { attempt, cardMailLine, showsCardMonth, unread } from './settings';

const card = (x = {}) => ({ type: 'credit', statement_day: 17, archived: false, ...x });

describe('showsCardMonth', () => {
  it('needs a card with a 結帳日; an archived one still counts in the reports', () => {
    expect(showsCardMonth([card()])).toBe(true);
    expect(showsCardMonth([card({ archived: true })])).toBe(true);
    expect(showsCardMonth([])).toBe(false);
    expect(showsCardMonth([card({ statement_day: null }), card({ type: 'bank' })])).toBe(false);
  });
});

describe('cardMailLine', () => {
  const r = (x: Partial<CardMail> = {}) => ({ enabled: true, status: 'ok' as const, read_at: '09:30', ...x });
  it('says nothing while 刷卡帶入 is off', () => expect(cardMailLine(r({ enabled: false, status: 'denied' }), 'idle')).toBeNull());
  it('tells when it was read', () => {
    expect(cardMailLine(r(), 'idle')).toEqual({ text: '上次讀取 09:30', bad: false, retry: false });
    expect(cardMailLine(r({ status: null, read_at: null }), 'idle')).toEqual({ text: '讀取中…', bad: false, retry: false });
  });
  it('gives the reason of every failure', () => {
    for (const [status, text] of [['denied', '沒有權限'], ['not_found', '找不到'], ['failed', '讀取失敗']] as const) {
      const line = cardMailLine(r({ status }), 'idle');
      expect(line).toMatchObject({ bad: true, retry: true });
      expect(line?.text).toMatch(new RegExp(`^${text}`));
    }
  });
  it('follows 再試一次', () => {
    expect(cardMailLine(r({ status: 'denied' }), 'reading')).toEqual({ text: '讀取中…', bad: false, retry: true });
    expect(cardMailLine(r({ status: 'denied' }), 'again')?.text).toMatch(/^還是讀不到。沒有權限/);
    expect(cardMailLine(r(), 'again')?.text).toBe('上次讀取 09:30');
  });
  it('does not repeat the old reason once the mail can be read', () => {
    const line = cardMailLine(r({ status: 'denied' }), 'slow');
    expect(line).toMatchObject({ bad: false, retry: true });
    expect(line?.text).toContain('讀得到');
    expect(line?.text).not.toMatch(/讀不到|沒有權限/);
  });
});

describe('attempt', () => {
  it('passes the answer on', async () => {
    expect(await attempt(async () => ({ ok: true as const, n: 1 }))).toEqual({ ok: true, n: 1 });
    expect(await attempt(async () => ({ ok: false as const, error: '不對' }))).toEqual({ ok: false, error: '不對' });
  });
  it('turns a broken call into an error', async () => {
    const r = await attempt(() => Promise.reject(new Error('RAW')));
    expect(r.ok).toBe(false);
    expect(JSON.stringify(r)).not.toContain('RAW');
  });
});

describe('unread', () => {
  it('is a failure that 設定 closed on before it could be read', () => {
    expect(unread({ text: '不對', at: 1000 }, 1140)).toBe('不對');
    expect(unread({ text: '不對', at: 1000 }, 4000)).toBeNull();
    expect(unread(null, 1000)).toBeNull();
  });
});
