/** How long 「確定刪除？」 waits for the second press. */
export const ARMED_MS = 4000;
const DOUBLE_CLICK_MS = 400;

/** What a press on a delete button does, given when it was first pressed (null: it wasn't). */
export function pressConfirm(armedAt: number | null, now: number): 'ask' | 'ignore' | 'run' {
  if (armedAt == null || now - armedAt >= ARMED_MS) return 'ask';
  return now - armedAt < DOUBLE_CLICK_MS ? 'ignore' : 'run';
}
