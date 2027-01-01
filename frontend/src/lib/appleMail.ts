import type { AppleMail } from '../types';

type Call = () => Promise<{ ok: true; mail: AppleMail } | { ok: false; error: string }>;

/** Never rejects, and keeps the original error text off the screen: any error is a failed read. */
export async function checkMail(call: Call): Promise<AppleMail> {
  try {
    const r = await call();
    return r.ok ? r.mail : { status: 'failed' };
  } catch {
    return { status: 'failed' };
  }
}

/** Why the mail can't be read and what to do (待確認刷卡, and 設定 with 再試一次). */
export function mailMessage(status: Exclude<AppleMail['status'], 'ok'>): string {
  return {
    denied: '沒有權限。到「系統設定 → 隱私權與安全性 → 完全取用磁碟」加入帳本 Ledger，再按 ⌘Q 結束並重新打開。',
    not_found: '找不到 Apple Mail 的資料，「郵件」可能還沒設定帳號。',
    failed: '讀取失敗。先打開「郵件」，再到帳本的設定按「再試一次」；還是不行，可能是 Apple Mail 的資料格式改了。',
  }[status];
}
