/** Parse JSON from model output that may be fenced or wrapped in prose. */
export function parseJsonLoose(text: string): unknown {
  const trimmed = text.trim();
  try {
    return JSON.parse(trimmed);
  } catch {
    // fall through
  }
  const fence = trimmed.match(/```(?:json)?\s*([\s\S]*?)```/i);
  if (fence?.[1]) {
    try {
      return JSON.parse(fence[1].trim());
    } catch {
      // fall through
    }
  }
  for (let i = 0; i < trimmed.length; i++) {
    const ch = trimmed[i];
    if (ch !== "{" && ch !== "[") continue;
    const end = findBalancedEnd(trimmed, i);
    if (end === -1) continue;
    try {
      return JSON.parse(trimmed.slice(i, end + 1));
    } catch {
      // try next opening bracket
    }
  }
  throw new Error(`No JSON found in model output: ${trimmed.slice(0, 120)}`);
}

function findBalancedEnd(s: string, start: number): number {
  const stack: string[] = [];
  let inString = false;
  let escaped = false;
  for (let i = start; i < s.length; i++) {
    const ch = s[i]!;
    if (inString) {
      if (escaped) escaped = false;
      else if (ch === "\\") escaped = true;
      else if (ch === '"') inString = false;
      continue;
    }
    if (ch === '"') inString = true;
    else if (ch === "{" || ch === "[") stack.push(ch === "{" ? "}" : "]");
    else if (ch === "}" || ch === "]") {
      if (stack.pop() !== ch) return -1;
      if (stack.length === 0) return i;
    }
  }
  return -1;
}

/** Pull name strings out of the common shapes models return. */
export function extractNames(value: unknown): string[] {
  const list = Array.isArray(value)
    ? value
    : value && typeof value === "object" && Array.isArray((value as { names?: unknown }).names)
      ? (value as { names: unknown[] }).names
      : [];
  return list
    .map((item) =>
      typeof item === "string"
        ? item
        : item && typeof item === "object" && typeof (item as { name?: unknown }).name === "string"
          ? (item as { name: string }).name
          : null,
    )
    .filter((n): n is string => !!n);
}

/** Recover the complete name entries from a response cut off mid-JSON (e.g. hit max_tokens). */
export function salvageNames(text: string): string[] {
  const objects = [...text.matchAll(/"name"\s*:\s*"((?:[^"\\]|\\.)*)"/g)].map((m) => m[1]!);
  if (objects.length) return objects;
  const start = text.search(/"names"\s*:\s*\[/);
  if (start === -1) return [];
  const list = text.slice(start).replace(/^"names"\s*:\s*\[/, "");
  return [...list.matchAll(/"((?:[^"\\]|\\.)*)"\s*(?=[,\]])/g)].map((m) => m[1]!);
}
