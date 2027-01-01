import { afterEach, describe, expect, it } from 'vitest';
import { onColor, parseHex } from './color';
import { categoryTone, IconBadge, setCategoryColors } from './icons';

// The same cases as tests/test_categories.py: both sides must read a code alike.
describe('parseHex', () => {
  it.each([
    ['#3A7BD5', '#3a7bd5'],
    ['3a7bd5', '#3a7bd5'],
    ['  #3A7BD5\t', '#3a7bd5'],
    ['#37B', '#3377bb'],
    ['37b', '#3377bb'],
    ['＃３Ａ７ＢＤ５', '#3a7bd5'],
    ['\u3000３７ｂ\u3000', '#3377bb'],
  ])('reads %j as %s', (typed, hex) => {
    expect(parseHex(typed)).toBe(hex);
  });
  it.each(['', '#', '#12', '#1234', '#12345', '#1234567', '#12345678', '##123456', '#12 345', '#gggggg', 'red', 'Rose', '   ', '٣٣٣', '#३३३', '#3a7bd5;', '\ufeff#3a7bd5', '\x1c#3a7bd5'])(
    'refuses %j',
    typed => {
      expect(parseHex(typed)).toBeNull();
    },
  );
});

describe('onColor', () => {
  it('takes white or the dark ink, whichever stands out more', () => {
    expect(onColor('#ffffff')).toBe('#1d1d3a');
    expect(onColor('#fff3b0')).toBe('#1d1d3a');
    expect(onColor('#000000')).toBe('#ffffff');
    expect(onColor('#14213d')).toBe('#ffffff');
  });
  it('compares contrast rather than halving the brightness', () => {
    expect(onColor('#3a7bd5')).toBe('#ffffff'); // 4.2 against 3.9
    expect(onColor('#ff0000')).toBe('#1d1d3a'); // 4.0 against 4.1
  });
});

describe('a category colour', () => {
  afterEach(() => setCategoryColors([]));
  const badge = (name: string) => IconBadge({ name: 'bowl', tone: 'expense', category: name }).props as { className: string; style: Record<string, string> };

  it('is the code itself, with an icon colour that reads on it', () => {
    setCategoryColors([{ name: '餐飲', kind: 'expense', color: '#fff3b0' }]);
    expect(categoryTone('餐飲', 'expense')).toBe('#fff3b0');
    expect(badge('餐飲').className).toContain('custom');
    expect(badge('餐飲').style).toEqual({ '--t': '#fff3b0', '--on-t': '#1d1d3a' });
  });
  it('stays a theme tone when picked from the swatches or automatic', () => {
    setCategoryColors([{ name: '餐飲', kind: 'expense', color: 'rose' }]);
    expect(categoryTone('餐飲', 'expense')).toBe('var(--tone-rose)');
    expect(badge('餐飲').className).not.toContain('custom');
    expect(badge('餐飲').style).toEqual({ '--t': 'var(--tone-rose)' });
    expect(categoryTone('交通', 'expense')).toBe('var(--tone-sky)');
  });
});
