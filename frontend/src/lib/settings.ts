import type { AccountRow, CardMail } from '../types';
import { mailMessage } from './appleMail';

type Fail = { ok: false; error: string };

/** Never rejects, and keeps the original error text off the screen. */
export async function attempt<T extends { ok: true }>(call: () => Promise<T | Fail>): Promise<T | Fail> {
  try {
    return await call();
  } catch {
    return { ok: false, error: '沒有完成，請再試一次。' };
  }
}

/** 「信用卡支出依帳單月份計」 does nothing without a 結帳日. Archived cards count: their charges are still in the reports. */
export function showsCardMonth(accounts: Pick<AccountRow, 'type' | 'statement_day'>[]): boolean {
  return accounts.some(a => a.type === 'credit' && a.statement_day != null);
}

/** Where 再試一次 is: not pressed, reading, read again without success, or readable but not read through yet. */
export type Retry = 'idle' | 'reading' | 'again' | 'slow';

/** The line under the 刷卡帶入 switch; null while it is off. retry: 再試一次 goes with it. */
export function cardMailLine(r: Pick<CardMail, 'enabled' | 'status' | 'read_at'>, retry: Retry): { text: string; bad: boolean; retry: boolean } | null {
  if (!r.enabled) return null;
  if (r.status === null) return { text: '讀取中…', bad: false, retry: false };
  if (r.status === 'ok') return { text: `上次讀取 ${r.read_at}`, bad: false, retry: false };
  if (retry === 'reading') return { text: '讀取中…', bad: false, retry: true };
  if (retry === 'slow') return { text: '讀得到「郵件」，還在讀取刷卡通知。一直沒有更新時再試一次。', bad: false, retry: true };
  return { text: (retry === 'again' ? '還是讀不到。' : '') + mailMessage(r.status), bad: true, retry: true };
}

/** A failure shown in 設定 for under a second when it closed, as when the click on 關閉 is also what saved the field. */
export function unread(failed: { text: string; at: number } | null, now: number): string | null {
  return failed && now - failed.at < 1000 ? failed.text : null;
}
