import { describe, expect, it } from 'vitest';
import type { CardMail } from '../types';
import { Saver, saveStart } from './saving';

/** A setting kept elsewhere, answered only when told to. */
function setup<T>(first: T) {
  const box = { saved: first, sent: [] as T[], answer: [] as ((ok: boolean) => void)[] };
  const saver = new Saver(() => {});
  const send = (v: T) => {
    box.sent.push(v);
    return new Promise<boolean>(resolve =>
      box.answer.push(ok => {
        if (ok) box.saved = v;
        resolve(ok);
      }),
    );
  };
  return {
    box,
    saver,
    send,
    save: (v: T) => saver.save('k', box.saved, v, send),
    shown: () => saver.shown('k', box.saved),
    answer: async (n: number, ok = true) => {
      box.answer[n](ok);
      await settle();
    },
  };
}
const settle = () => new Promise(resolve => setTimeout(resolve, 0));

describe('a switch', () => {
  it('sends what was chosen, though React has put the box back by then', async () => {
    const t = setup(false);
    const box = { checked: true };
    t.saver.toggle('k', false, t.send).onChange({ target: box });
    box.checked = false; // controlled: undone right after the event
    await settle();
    expect(t.box.sent).toEqual([true]);
  });
  it('shows the new value at once, and the real one when refused', async () => {
    const t = setup(false);
    const box = () => t.saver.toggle('k', t.box.saved, t.send);
    box().onChange({ target: { checked: true } });
    expect(box().checked).toBe(true);
    await settle();
    await t.answer(0, false);
    expect(box().checked).toBe(false);
  });
  it('ends where the second of two quick presses left it', async () => {
    const t = setup(false);
    const box = () => t.saver.toggle('k', t.box.saved, t.send);
    box().onChange({ target: { checked: true } });
    box().onChange({ target: { checked: false } });
    await settle();
    await t.answer(0);
    expect(box().checked).toBe(false); // the first answer doesn't show in between
    await t.answer(1);
    expect(t.box.sent).toEqual([true, false]);
    expect(box().checked).toBe(false);
  });
});

describe('save', () => {
  it('leaves nothing over the saved value once all are answered', async () => {
    const t = setup('a');
    void t.save('b');
    void t.save('c');
    void t.save('b');
    await settle();
    for (const n of [0, 1, 2]) await t.answer(n);
    expect(t.box.sent).toEqual(['b', 'c', 'b']);
    t.box.saved = 'd'; // changed elsewhere
    expect(t.shown()).toBe('d');
  });
  it('compares with what is on its way: 8 → 9 → 8 ends at 8', async () => {
    const t = setup('8');
    void t.save('9');
    void t.save('8');
    await settle();
    await t.answer(0);
    expect(t.shown()).toBe('8');
    await t.answer(1);
    expect([t.box.saved, t.shown()]).toEqual(['8', '8']);
  });
  it('goes back to the last one accepted', async () => {
    const t = setup('8');
    void t.save('9');
    void t.save('x');
    await settle();
    await t.answer(0);
    expect(t.shown()).toBe('x');
    await t.answer(1, false);
    expect(t.shown()).toBe('9');
  });
  it('sends nothing for what is there already', async () => {
    const t = setup('8');
    await t.save('8');
    expect(t.box.sent).toEqual([]);
  });
  it('sends the next one only after the answer', async () => {
    const saver = new Saver(() => {});
    const sent: string[] = [];
    let answer = (_: boolean) => {};
    const first = saver.save('a', '1', '2', v => (sent.push(v), new Promise<boolean>(resolve => (answer = resolve))));
    const second = saver.save('b', '1', '3', async v => (sent.push(v), true));
    await settle();
    expect(sent).toEqual(['2']);
    answer(true);
    await Promise.all([first, second]);
    expect(sent).toEqual(['2', '3']);
  });
  it('goes on after one that broke', async () => {
    const t = setup('8');
    await expect(t.saver.save('k', '8', '9', () => Promise.reject(new Error('x')))).rejects.toThrow();
    expect(t.shown()).toBe('8');
    void t.save('7');
    await settle();
    expect(t.box.sent).toEqual(['7']);
  });
});

describe('saveStart', () => {
  it('keeps the account chosen just before, not the one on screen', async () => {
    const card = { bank: 'x', bank_name: 'x', last4: '1234', account_id: null as number | null, start: '2026-12-01', ignored: true };
    const answer = () => Promise.resolve({ ok: true as const, card_mail: { cards: [{ ...card }] } as CardMail });
    const calls = {
      cardMail: answer,
      saveCardNumber: (_b: string, _l: string, account: number | null, start?: string | null, ignored = false) => {
        Object.assign(card, { account_id: account, ignored }, start ? { start } : {});
        return answer();
      },
    };
    const saver = new Saver(() => {});
    const old = { ...card };
    const a = saver.save('account', 'ignore', '7', async () => (await calls.saveCardNumber('x', '1234', 7)).ok);
    const b = saver.save('start', old.start, '2026-11-01', async v => (await saveStart(calls, old, v)).ok);
    expect(await Promise.all([a, b])).toEqual([true, true]);
    expect(card).toMatchObject({ account_id: 7, ignored: false, start: '2026-11-01' });
  });
});
