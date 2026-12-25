import { describe, expect, it } from 'vitest';
import { ARMED_MS, pressConfirm } from './confirm';

describe('pressConfirm', () => {
  it('asks on the first press', () => expect(pressConfirm(null, 1000)).toBe('ask'));
  it('ignores the second half of a double click', () => {
    expect(pressConfirm(1000, 1000)).toBe('ignore');
    expect(pressConfirm(1000, 1399)).toBe('ignore');
  });
  it('runs on a deliberate second press', () => {
    expect(pressConfirm(1000, 1400)).toBe('run');
    expect(pressConfirm(1000, 1000 + ARMED_MS - 1)).toBe('run');
  });
  it('asks again once the question has expired', () => expect(pressConfirm(1000, 1000 + ARMED_MS)).toBe('ask'));
});
