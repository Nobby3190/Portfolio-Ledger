import { describe, expect, it } from 'vitest';
import type { TxFields } from '../types';
import { toLine } from './Composer';

const base: TxFields = {
  kind: 'income', more: 'deposit', amount: '100', category: '薪資', account: '外幣', to_account: '', symbol: '', qty: '', price: '',
  fee: '', tax: '', fx: '30', date: '2026-12-18', note: '',
};

describe('toLine', () => {
  it('keeps the rate an entry was recorded at', () => {
    expect(toLine(base, '2026-12-19')).toBe('收入 100 薪資 @外幣 匯 30 2026-12-18');
    expect(toLine({ ...base, kind: 'more' }, '2026-12-19')).toBe('存 100 @外幣 匯 30 2026-12-18');
    expect(toLine({ ...base, kind: 'cash_dividend', symbol: 'VOO' }, '2026-12-19')).toBe('息 VOO 100 @外幣 匯 30 2026-12-18');
    expect(toLine({ ...base, fx: '' }, '2026-12-19')).toBe('收入 100 薪資 @外幣 2026-12-18');
  });
});
