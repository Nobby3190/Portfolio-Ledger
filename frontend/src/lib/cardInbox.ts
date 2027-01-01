import type { CardItem, CardMail, CardPick } from '../types';

/** What was changed by hand in a row of 待確認刷卡; the rest follows what the app suggests. */
export interface Pick {
  checked?: boolean;
  category?: number | null;
  account?: number; // where it was going when last on screen
}

/** A tick is for the account on screen: a row that now goes to another one is unticked, until it is ticked again.
 *  Returns the same object when nothing changed. */
export function followAccounts(picks: Record<number, Pick>, items: CardItem[]): Record<number, Pick> {
  const changed = items.filter(i => picks[i.id]?.account !== i.account_id);
  if (changed.length === 0) return picks;
  const next = { ...picks };
  for (const i of changed) {
    const old = picks[i.id];
    next[i.id] = { ...old, account: i.account_id, ...(old?.account === undefined ? {} : { checked: false }) };
  }
  return next;
}

export function rowsOf(items: CardItem[], picks: Record<number, Pick>) {
  return items.map(item => {
    const pick = picks[item.id];
    const category = pick?.category === undefined ? item.category_id : pick.category;
    const ready = !item.blocked && category != null; // may be ticked
    return { item, category, ready, checked: ready && (pick?.checked ?? item.checked) };
  });
}

/** What 記錄 sends. */
export function chosen(rows: ReturnType<typeof rowsOf>): CardPick[] {
  return rows.flatMap(r => (r.checked && r.category != null ? [{ id: r.item.id, category_id: r.category, account_id: r.item.account_id }] : []));
}

/** Choosing a category also ticks the row, unless it may be recorded already or was ticked or unticked by hand. */
export function pickCategory(item: CardItem, pick: Pick | undefined, category: number | null): Pick {
  const doubtful = item.tags.some(t => t.warn);
  return { category, checked: pick?.checked ?? (category == null || doubtful ? undefined : true) };
}

const md = (day: string) => `${Number(day.slice(5, 7))}/${Number(day.slice(8, 10))}`;

export function days(list: string[]): string {
  return list.slice(0, 3).map(md).join('、') + (list.length > 3 ? ` 等 ${list.length} 封` : '');
}

export function problemText(p: CardMail['problems'][number]): string {
  const which = `${p.bank_name} ${days(p.days)} 的刷卡通知`;
  return which + { partial: '還沒下載完整，到「郵件」打開那封信。', failed: '檔案讀不到，會再試；一直這樣的話，裡面的刷卡請自己記。', unreadable: '讀不懂，裡面的刷卡請自己記。' }[p.status];
}

export function worthShowing(r: CardMail): boolean {
  return r.enabled && (r.items.length + r.unlinked.length + r.problems.length > 0 || (r.status !== null && r.status !== 'ok'));
}
