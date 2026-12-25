import type { TxFields } from '../types';

type Value = string | number | boolean | null | undefined | readonly string[];

// A field never filled in, an empty one and an unticked box are the same thing to the user.
const plain = (v: Value): string => (Array.isArray(v) ? [...v].sort().join('\n') : v == null || v === false ? '' : String(v));

/** Whether a form differs from what it opened with. */
export function fieldsChanged<T extends object>(now: T, was: T, keys = [...new Set([...Object.keys(now), ...Object.keys(was)])] as (keyof T)[]): boolean {
  return keys.some(k => plain(now[k] as Value) !== plain(was[k] as Value));
}

export interface ComposerDraft {
  fields: TxFields;
  repeat: boolean; // 每月重複
}

/** 記一筆 against `was`: what it opened with plus everything the form filled in by itself since (Composer keeps it).
 *  `autoOpening` is the 期初 the account decides while the user hasn't. */
export function composerChanged(now: ComposerDraft, was: ComposerDraft, autoOpening: boolean): boolean {
  const full = (d: ComposerDraft) => ({ ...d.fields, opening: d.fields.opening ?? autoOpening, repeat: d.repeat });
  return fieldsChanged(full(now), full(was));
}
