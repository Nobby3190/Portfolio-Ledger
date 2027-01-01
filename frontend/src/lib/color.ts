/** Colour codes typed in 管理分類 (DESIGN.md「管理分類」). */

/** A typed colour code as `#rrggbb`, or null if it isn't one: 3 or 6 hex digits, with or without #, any
 *  case, full-width too. finance._hex_color is the same rule. */
export function parseHex(text: string): string | null {
  const m = /^[ \t\r\n]*#?([0-9a-f]{3}|[0-9a-f]{6})[ \t\r\n]*$/.exec(text.normalize('NFKC').toLowerCase());
  if (!m) return null;
  return `#${m[1].length === 3 ? m[1].replace(/./g, '$&$&') : m[1]}`;
}

const DARK = '#1d1d3a';

/** WCAG relative luminance of a `#rrggbb`. */
function luminance(hex: string): number {
  const [r, g, b] = [1, 3, 5].map(i => {
    const v = parseInt(hex.slice(i, i + 2), 16) / 255;
    return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

/** The icon colour on a `#rrggbb` tile: white or a dark ink, whichever has more contrast. */
export function onColor(hex: string): string {
  const l = luminance(hex);
  return 1.05 / (l + 0.05) >= (l + 0.05) / (luminance(DARK) + 0.05) ? '#ffffff' : DARK;
}
