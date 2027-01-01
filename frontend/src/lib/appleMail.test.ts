import { describe, expect, it } from 'vitest';
import { checkMail, mailMessage } from './appleMail';

describe('mailMessage', () => {
  it('says it can read, and over how many days', () => expect(mailMessage({ status: 'ok', days: 120, groups: [] })).toEqual({ text: '讀得到，最近 120 天的國泰世華信件：', bad: false }));
  it('points to the setting without permission', () => {
    const m = mailMessage({ status: 'denied' });
    expect(m.bad).toBe(true);
    for (const part of ['系統設定 → 隱私權與安全性 → 完全取用磁碟', '帳本 Ledger', '重新打開']) expect(m.text).toContain(part);
  });
  it('tells missing data from a failed read', () => {
    expect(mailMessage({ status: 'not_found' }).text).toContain('找不到');
    expect(mailMessage({ status: 'failed' }).text).toContain('讀取失敗');
  });
});

describe('checkMail', () => {
  it('passes on what was found', async () => expect(await checkMail(async () => ({ ok: true, mail: { status: 'denied' } }))).toEqual({ status: 'denied' }));
  it('turns an error or a refused call into a failed read, without the original text', async () => {
    expect(await checkMail(async () => ({ ok: false, error: 'RAW' }))).toEqual({ status: 'failed' });
    expect(await checkMail(() => Promise.reject(new Error('RAW')))).toEqual({ status: 'failed' });
    expect(
      await checkMail(() => {
        throw new Error('RAW');
      }),
    ).toEqual({ status: 'failed' });
  });
});
