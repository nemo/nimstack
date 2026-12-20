import type { Candidate, FilteredName } from "./types.ts";

export interface FilterOptions {
  minLength: number;
  maxLength: number;
  avoid: string[];
  exclude?: Set<string>;
}

/** Lowercase, strip accents, a trailing ".com", and anything that isn't a letter or digit. */
export function normalizeName(raw: string): string {
  return raw
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .trim()
    .replace(/\.com$/, "")
    .replace(/[^a-z0-9]/g, "");
}

export function filterNames(candidates: Candidate[], opts: FilterOptions): FilteredName[] {
  const avoid = opts.avoid.map((a) => normalizeName(a)).filter(Boolean);
  const byName = new Map<string, Candidate[]>();
  for (const cand of candidates) {
    const name = normalizeName(cand.name);
    if (!/^[a-z]+$/.test(name)) continue;
    if (name.length < opts.minLength || name.length > opts.maxLength) continue;
    if (avoid.some((a) => name.includes(a))) continue;
    if (opts.exclude?.has(name)) continue;
    const list = byName.get(name) ?? [];
    list.push(cand);
    byName.set(name, list);
  }
  return [...byName.entries()].map(([name, sources]) => ({
    name,
    sources,
    modelCount: new Set(sources.map((s) => s.model)).size,
  }));
}
