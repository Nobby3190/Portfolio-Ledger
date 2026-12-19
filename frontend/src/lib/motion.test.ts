import { describe, expect, it } from 'vitest';
import { resample } from './motion';
import { sortHoldings } from './holdings';

describe('resample', () => {
  it('keeps the ends and the shape when the number of points changes', () => {
    expect(resample([0, 10], 5)).toEqual([0, 2.5, 5, 7.5, 10]);
    expect(resample([0, 5, 10, 5, 0], 3)).toEqual([0, 10, 0]);
  });
  it('returns the same values for the same length, and copes with one or none', () => {
    expect(resample([1, 2, 3], 3)).toEqual([1, 2, 3]);
    expect(resample([4], 3)).toEqual([4, 4, 4]);
    expect(resample([], 3)).toEqual([]);
    expect(resample([1, 2], 1)).toEqual([1]);
  });
});

describe('sortHoldings', () => {
  const h = (symbol: string, value: number, day: number | null, pnl: number) => ({ symbol, sort: { value, day, pnl } });
  const list = [h('A', 300, 0.01, -5), h('B', 200, null, 9), h('C', 100, 0.03, 2)];
  const order = (key: 'value' | 'day' | 'pnl', desc: boolean) => sortHoldings(list, { key, desc }).map(x => x.symbol).join('');
  it('sorts either way', () => {
    expect(order('value', true)).toBe('ABC');
    expect(order('value', false)).toBe('CBA');
    expect(order('pnl', true)).toBe('BCA');
  });
  it('puts a holding without a quote last both ways', () => {
    expect(order('day', true)).toBe('CAB');
    expect(order('day', false)).toBe('ACB');
  });
});
