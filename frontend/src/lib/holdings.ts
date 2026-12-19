export type SortKey = 'value' | 'day' | 'pnl';
export interface SortBy {
  key: SortKey;
  desc: boolean;
}

/** Holdings in the chosen order; ones without the figure (no quote yet) go last either way. */
export function sortHoldings<T extends { sort: Record<SortKey, number | null> }>(list: T[], { key, desc }: SortBy): T[] {
  return [...list].sort((a, b) => {
    const x = a.sort[key];
    const y = b.sort[key];
    if (x == null || y == null) return Number(x == null) - Number(y == null);
    return desc ? y - x : x - y;
  });
}

const KEY = 'ledger.holdings.sort';

export function readSort(): SortBy {
  try {
    const s = JSON.parse(localStorage.getItem(KEY) ?? 'null');
    if (s && ['value', 'day', 'pnl'].includes(s.key)) return { key: s.key, desc: s.desc !== false };
  } catch {
    // unreadable: the default
  }
  return { key: 'value', desc: true };
}

export function saveSort(s: SortBy) {
  try {
    localStorage.setItem(KEY, JSON.stringify(s));
  } catch {
    // private window: the choice just isn't remembered
  }
}
