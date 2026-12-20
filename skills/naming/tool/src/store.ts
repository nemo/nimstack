import { appendFileSync, existsSync, mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";

const writeAtomic = (path: string, data: string) => {
  mkdirSync(dirname(path), { recursive: true });
  const tmp = `${path}.${process.pid}.tmp`;
  writeFileSync(tmp, data);
  renameSync(tmp, path);
};

/** One run's directory: JSON per phase, plus a call log that the spend total is rebuilt from. */
export class RunStore {
  readonly dir: string;

  constructor(dir: string) {
    this.dir = dir;
    mkdirSync(dir, { recursive: true });
  }

  path(name: string): string {
    return join(this.dir, name);
  }

  has(name: string): boolean {
    return existsSync(this.path(name));
  }

  load<T>(name: string): T | undefined {
    return this.has(name) ? (JSON.parse(readFileSync(this.path(name), "utf8")) as T) : undefined;
  }

  save(name: string, data: unknown): void {
    writeAtomic(this.path(name), JSON.stringify(data, null, 2));
  }

  writeText(name: string, text: string): void {
    writeAtomic(this.path(name), text);
  }

  logCall(entry: { phase: string; task: string; model: string; costUsd: number; ok: boolean; error?: string }): void {
    appendFileSync(this.path("calls.jsonl"), JSON.stringify({ at: new Date().toISOString(), ...entry }) + "\n");
  }

  spentSoFar(): number {
    if (!this.has("calls.jsonl")) return 0;
    return readFileSync(this.path("calls.jsonl"), "utf8")
      .split("\n")
      .filter(Boolean)
      .reduce((acc, line) => acc + ((JSON.parse(line) as { costUsd?: number }).costUsd ?? 0), 0);
  }
}

/** A small JSON cache shared across runs, with a time-to-live per entry. */
export class Cache<T> {
  private readonly file: string;
  private readonly ttlMs: number;
  private data: Record<string, { at: number; value: T }>;
  private dirty = false;

  constructor(file: string, ttlDays: number) {
    this.file = file;
    this.ttlMs = ttlDays * 86_400_000;
    this.data = existsSync(file) ? JSON.parse(readFileSync(file, "utf8")) : {};
  }

  get(key: string): T | undefined {
    const e = this.data[key];
    if (!e || Date.now() - e.at > this.ttlMs) return undefined;
    return e.value;
  }

  set(key: string, value: T): void {
    this.data[key] = { at: Date.now(), value };
    this.dirty = true;
  }

  flush(): void {
    if (this.dirty) writeAtomic(this.file, JSON.stringify(this.data));
    this.dirty = false;
  }
}

/** Run async tasks with at most `limit` in flight. */
export async function mapLimit<T, R>(items: T[], limit: number, fn: (item: T, index: number) => Promise<R>): Promise<R[]> {
  const out = new Array<R>(items.length);
  let next = 0;
  const workers = Array.from({ length: Math.max(1, Math.min(limit, items.length)) }, async () => {
    while (next < items.length) {
      const i = next++;
      out[i] = await fn(items[i]!, i);
    }
  });
  await Promise.all(workers);
  return out;
}
