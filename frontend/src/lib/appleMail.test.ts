import { describe, expect, it } from 'vitest';
import { checkMail, mailMessage } from './appleMail';

describe('mailMessage', () => {
  it('points to the setting without permission', () => {
    for (const part of ['系統設定 → 隱私權與安全性 → 完全取用磁碟', '帳本 Ledger', '重新打開']) expect(mailMessage('denied')).toContain(part);
  });
  it('tells missing data from a failed read', () => {
    expect(mailMessage('not_found')).toContain('找不到');
    expect(mailMessage('failed')).toContain('讀取失敗');
  });
  it('names the button there is', () => expect(mailMessage('failed')).toContain('再試一次'));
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
