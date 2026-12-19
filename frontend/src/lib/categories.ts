import type { Category } from '../types';

/** One kind's categories in the order set in 管理分類: each top, then its subcategories; archived last
 *  among its siblings (finance.move_category swaps within those). */
export function categoryTree(cats: Category[], kind: Category['kind']) {
  const mine = cats
    .filter(c => c.kind === kind)
    .sort((a, b) => Number(a.archived) - Number(b.archived) || a.sort - b.sort || a.id - b.id);
  const tops = mine.filter(c => c.parent_id == null || !mine.some(p => p.id === c.parent_id));
  const levels = tops.map(t => mine.filter(c => c.parent_id === t.id));
  const rows = tops.flatMap((t, i) => [{ c: t, sibs: tops }, ...levels[i].map(k => ({ c: k, sibs: levels[i] }))]);
  return { tops, rows };
}
