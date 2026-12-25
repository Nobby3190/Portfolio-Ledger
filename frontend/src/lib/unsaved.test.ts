import { describe, expect, it } from 'vitest';
import type { TxFields } from '../types';
import { composerChanged, fieldsChanged } from './unsaved';

const blank: TxFields = {
  kind: 'expense', more: 'deposit', amount: '', category: '', account: '台新', to_account: '', symbol: '', qty: '', price: '',
  fee: '', tax: '', fx: '', date: '2026-12-25', note: '', backfill: false, dca: false,
};

describe('fieldsChanged', () => {
  it('compares by value; a missing field equals an empty or unticked one', () => {
    expect(fieldsChanged({ name: '現金', rate: '', archived: false }, { name: '現金' })).toBe(false);
    expect(fieldsChanged({ name: '現金 2' }, { name: '現金' })).toBe(true);
    expect(fieldsChanged({ name: '現金', archived: true }, { name: '現金' })).toBe(true);
  });
  it('ignores the order of a ticked list', () => {
    expect(fieldsChanged({ c: ['USD', 'TWD'] }, { c: ['TWD', 'USD'] })).toBe(false);
    expect(fieldsChanged({ c: ['TWD'] }, { c: ['TWD', 'USD'] })).toBe(true);
  });
});

describe('composerChanged', () => {
  const was = { fields: blank, repeat: false };
  const changed = (patch: Partial<TxFields>, repeat = false, autoOpening = false) =>
    composerChanged({ fields: { ...blank, ...patch }, repeat }, was, autoOpening);

  it('is false for an untouched form', () => expect(changed({})).toBe(false));
  it('follows what is typed, and goes back when it is cleared', () => {
    expect(changed({ amount: '120' })).toBe(true);
    expect(changed({ note: '午餐' })).toBe(true);
    expect(changed({ amount: '' })).toBe(false);
  });
  it('counts a picked date and account until they are put back', () => {
    expect(changed({ date: '2026-12-20' })).toBe(true);
    expect(changed({ account: '現金' })).toBe(true);
    expect(changed({ date: blank.date, account: blank.account })).toBe(false);
  });
  it('counts ticked options until they are unticked', () => {
    expect(changed({ gross: true })).toBe(true);
    expect(changed({ gross: false })).toBe(false);
    expect(changed({}, true)).toBe(true);
    expect(composerChanged({ fields: blank, repeat: false }, { fields: blank, repeat: true }, false)).toBe(true);
  });
  it('compares 期初 with what the account decides by itself', () => {
    expect(changed({ opening: true }, false, false)).toBe(true);
    expect(changed({ opening: false }, false, false)).toBe(false);
    expect(changed({ opening: false }, false, true)).toBe(true);
    expect(changed({ opening: true }, false, true)).toBe(false);
  });
});
