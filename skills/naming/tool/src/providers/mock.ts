import type { FastlyResult, ModelInfo, RdapResult, TrademarkHit } from "../types.ts";
import type { LlmCall, LlmResult, Providers } from "./types.ts";

/** FNV-1a, for deterministic fake data. */
export function hash(s: string): number {
  let h = 0x811c9dc5;
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i);
    h = Math.imul(h, 0x01000193);
  }
  return h >>> 0;
}

const MOCK_MODEL_IDS = [
  "anthropic/claude-haiku-5.5",
  "anthropic/claude-sonnet-5.5",
  "openai/gpt-6.2-sol",
  "google/gemini-4-hydrogen",
  "deepseek/deepseek-v4.1-flash-1214",
  "moonshotai/kimi-k3.1-pro",
  "qwen/qwen3.8-flash",
  "x-ai/grok-4.7",
  "meta-llama/llama-4-maverick",
  "mistralai/mistral-large-4-0",
  "thinkingmachines/inkling-2-small",
  "thinkingmachines/inkling-2-mini",
];

const ANGLE_POOL = [
  "Light and warmth",
  "Ledger craft",
  "Calm water",
  "Studio tools",
  "Latin roots",
  "Friendly invented words",
  "Small animals",
  "Paper and ink",
  "Navigation",
  "Gardening",
  "Musical tempo",
  "Kitchen metaphors",
];

const SYLLABLES = ["la", "ve", "mo", "ri", "ta", "no", "ka", "lu", "sen", "mira", "ora", "pel", "quin", "zo", "bel", "dri", "fa", "tem"];

function fakeName(seed: number): string {
  const parts = 2 + (seed % 2);
  let s = "";
  let x = seed;
  for (let i = 0; i < parts; i++) {
    s += SYLLABLES[x % SYLLABLES.length];
    x = Math.floor(x / SYLLABLES.length) + 7919 * (i + 1);
  }
  return s;
}

export interface MockOptions {
  costPerCall?: number;
}

export function mockProviders(opts: MockOptions = {}): Providers & { calls: { llm: number; domain: number; trademark: number } } {
  const costPerCall = opts.costPerCall ?? 0.002;
  const calls = { llm: 0, domain: 0, trademark: 0 };
  const models: (ModelInfo & { created: number })[] = MOCK_MODEL_IDS.map((id, i) => ({
    id,
    created: 1_800_000_000 - i,
    promptPrice: 0,
    // makes the upper-bound estimate (maxTokens × price) at least the actual cost
    completionPrice: costPerCall / 500,
    supportsStructured: true,
    supportsReasoning: false,
  }));

  const complete = async (call: LlmCall): Promise<LlmResult> => {
    calls.llm++;
    const seed = hash(call.model.id + call.task + call.user);
    let out: unknown;
    switch (call.task) {
      case "angles":
        out = {
          angles: Array.from({ length: 5 }, (_, i) => {
            const title = ANGLE_POOL[(seed + i * 5) % ANGLE_POOL.length]!;
            return { title, description: `Names drawn from ${title.toLowerCase()}.` };
          }),
        };
        break;
      case "merge": {
        const ids = [...call.user.matchAll(/\[(p\d+)\]/g)].map((m) => m[1]!);
        const merged = [];
        for (let i = 0; i < ids.length; i += 3) merged.push(ids.slice(i, i + 3));
        out = {
          angles: merged.slice(0, 14).map((sources, i) => ({
            title: `Merged angle ${i + 1}`,
            description: `Combines ${sources.join(", ")}.`,
            sources,
          })),
        };
        break;
      }
      case "names":
      case "refine":
        out = {
          names: Array.from({ length: 20 }, (_, i) => {
            const n = fakeName(hash(`${seed}:${i}`));
            // sprinkle junk the filter should remove
            const name = i === 3 ? `${n}cloud` : i === 7 ? `${n}2go` : i === 11 ? n.toUpperCase() : n;
            return { name, rationale: "mock" };
          }),
        };
        break;
      case "judge": {
        const line = call.user.split("\n").find((l) => l.startsWith("NAMES:")) ?? "NAMES: []";
        const names = JSON.parse(line.slice(6)) as string[];
        out = {
          scores: names.map((name) => {
            const h = hash(name);
            return {
              name,
              fit: 3 + (h % 8),
              memorability: 3 + ((h >> 3) % 8),
              radio: 3 + ((h >> 6) % 8),
              distinctiveness: 3 + ((h >> 9) % 8),
              trademarkRisk: h % 11 === 0,
              rationale: "mock score",
            };
          }),
        };
        break;
      }
      case "classes":
        out = { classes: [9, 42], rationale: "software" };
        break;
    }
    return { text: "```json\n" + JSON.stringify(out) + "\n```", costUsd: costPerCall };
  };

  return {
    calls,
    llm: { listModels: async () => models, complete },
    domains: {
      rdap: async (domain): Promise<RdapResult> => {
        calls.domain++;
        return { status: hash(domain) % 10 < 5 ? "registered" : "unregistered" };
      },
      fastly: async (domain, scope): Promise<FastlyResult> => {
        calls.domain++;
        const h = hash(domain) % 10;
        if (h < 5) {
          return h % 3 === 0
            ? { status: "active marketed priced", offers: [{ vendor: "afternic", price: 1000 + h * 500, currency: "USD" }], scope }
            : { status: "active", offers: [], scope };
        }
        return { status: h === 9 ? "inactive premium" : "undelegated inactive", offers: [], scope };
      },
    },
    trademarks: {
      source: "mock",
      search: async (name): Promise<TrademarkHit[]> => {
        calls.trademark++;
        const h = hash(name) % 7;
        if (h === 0) return [{ mark: name.toUpperCase(), live: true, classes: [42], id: "90000001" }];
        if (h === 1) return [{ mark: `${name.toUpperCase()}X`, live: true, classes: [9], id: "90000002" }];
        return [];
      },
    },
  };
}
