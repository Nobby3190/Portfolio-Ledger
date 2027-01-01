import type { CardMail } from '../types';

type Send<T> = (value: T) => Promise<boolean>; // whether it was accepted; what is saved is up to date by then
type MailAnswer = { ok: true; card_mail: CardMail } | { ok: false; error: string };

/** Saves one change at a time, in the order made. Until its answer is in, a change is what the screen shows;
 *  after that it is what is really saved. onChange: show again. */
export class Saver {
  private turn: Promise<unknown> = Promise.resolve();
  private latest = new Map<string, { value: unknown }>(); // the last change of each setting, while on its way

  constructor(private onChange: () => void) {}

  queue<T>(job: () => Promise<T>): Promise<T> {
    const mine = this.turn.then(job);
    this.turn = mine.catch(() => {}); // the next one goes on
    return mine;
  }

  shown<T>(key: string, saved: T): T {
    const change = this.latest.get(key);
    return change ? (change.value as T) : saved;
  }

  async save<T>(key: string, saved: T, value: T, send: Send<T>): Promise<boolean> {
    if (value === this.shown(key, saved)) return true;
    const change = { value };
    this.latest.set(key, change);
    this.onChange();
    try {
      return await this.queue(() => send(value));
    } finally {
      if (this.latest.get(key) === change) this.latest.delete(key); // not one made since
      this.onChange();
    }
  }

  /** For a checkbox. The value is read in the event: React puts the box back right after it. */
  toggle(key: string, saved: boolean, send: Send<boolean>) {
    return {
      checked: this.shown(key, saved),
      onChange: (e: { target: { checked: boolean } }) => void this.save(key, saved, e.target.checked, send),
    };
  }
}

/** A card's 開始日期. The account and 不帶入 are sent along, so they are read when it is this one's turn. */
export async function saveStart(
  calls: {
    cardMail(): Promise<MailAnswer>;
    saveCardNumber(bank: string, last4: string, accountId: number | null, start: string | null, ignored: boolean): Promise<MailAnswer>;
  },
  card: { bank: string; last4: string },
  start: string,
): Promise<MailAnswer> {
  const r = await calls.cardMail();
  if (!r.ok) return r;
  const now = r.card_mail.cards.find(c => c.bank === card.bank && c.last4 === card.last4);
  if (!now) return { ok: false, error: '找不到這張卡，開始日期沒有改變' };
  return calls.saveCardNumber(card.bank, card.last4, now.account_id, start, now.ignored);
}
