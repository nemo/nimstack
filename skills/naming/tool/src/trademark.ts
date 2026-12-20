import { normalizeName } from "./filter.ts";
import type { TrademarkHit, TrademarkLevel } from "./types.ts";

/**
 * Only marks that are genuinely close count: identical, containing the name (or contained in it),
 * or within about one edit per five letters. Search backends return many loose fuzzy matches.
 * A live identical mark in a target class is a conflict; any other close live hit is a flag.
 * An empty class list means every class counts. Dead marks are ignored.
 */
export function classifyTrademark(
  name: string,
  hits: TrademarkHit[],
  classes: number[],
): { name: string; level: TrademarkLevel; hits: TrademarkHit[] } {
  const target = normalizeName(name);
  const close = hits.filter((h) => h.live && isClose(target, normalizeName(h.mark)));
  const inClass = (h: TrademarkHit) => classes.length === 0 || h.classes.some((c) => classes.includes(c));
  const conflict = close.some((h) => normalizeName(h.mark) === target && inClass(h));
  const level: TrademarkLevel = conflict ? "conflict" : close.length > 0 ? "flag" : "clear";
  return { name, level, hits: close };
}

function isClose(name: string, mark: string): boolean {
  if (!mark) return false;
  if (mark === name) return true;
  if (mark.length >= 4 && (mark.includes(name) || name.includes(mark))) return true;
  return editDistance(name, mark) <= Math.max(1, Math.floor(name.length / 5));
}

function editDistance(a: string, b: string): number {
  if (Math.abs(a.length - b.length) > 3) return 99;
  let prev = Array.from({ length: b.length + 1 }, (_, i) => i);
  for (let i = 1; i <= a.length; i++) {
    const cur = [i];
    for (let j = 1; j <= b.length; j++) {
      cur[j] = Math.min(prev[j]! + 1, cur[j - 1]! + 1, prev[j - 1]! + (a[i - 1] === b[j - 1] ? 0 : 1));
    }
    prev = cur;
  }
  return prev[b.length]!;
}
