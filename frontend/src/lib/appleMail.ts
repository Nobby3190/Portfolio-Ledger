import type { AppleMail } from '../types';

export const MAIL_KINDS = { notice: '消費通知', bill: '電子帳單' } as const;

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

/** What the 檢查 button found, in a line (設定 → Apple Mail). */
export function mailMessage(mail: AppleMail): { text: string; bad: boolean } {
  switch (mail.status) {
    case 'ok':
      return { text: `讀得到，最近 ${mail.days} 天的國泰世華信件：`, bad: false };
    case 'denied':
      return { text: '沒有權限。到「系統設定 → 隱私權與安全性 → 完全取用磁碟」加入帳本 Ledger，再按 ⌘Q 結束並重新打開。', bad: true };
    case 'not_found':
      return { text: '找不到 Apple Mail 的資料，「郵件」可能還沒設定帳號。', bad: true };
    case 'failed':
      return { text: '讀取失敗。先打開「郵件」再檢查一次；還是不行，可能是 Apple Mail 的資料格式改了。', bad: true };
  }
}
