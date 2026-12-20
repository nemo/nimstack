import { parse as parseYaml } from "yaml";
import type { ModelInfo } from "./types.ts";

export interface BriefConfig {
  title: string;
  costLimitUsd: number;
  /** Exact OpenRouter ids or globs (`*` any run, `?` one character); each resolves to the newest matching model. */
  roster: string[];
  judgeModel: string;
  anglesPerModel: number;
  namesPerCell: number;
  minLength: number;
  maxLength: number;
  avoid: string[];
  trademarkClasses: number[];
  judgeWeights: { fit: number; memorability: number; radio: number; distinctiveness: number };
  refineRounds: number;
  refineTopN: number;
  maxDomainChecks: number;
  trademark: { topN: number };
  fullMatrix: boolean;
  concurrency: { llm: number; rdap: number; fastly: number };
}

export interface Brief {
  config: BriefConfig;
  prose: string;
}

export const DEFAULT_ROSTER = [
  "anthropic/claude-haiku-*",
  "anthropic/claude-sonnet-*",
  "openai/gpt-*-sol",
  "google/gemini-4-hydrogen",
  "deepseek/deepseek-v*-flash*",
  "moonshotai/kimi-k*",
  "qwen/qwen3.?-flash",
  "x-ai/grok-4*",
  "meta-llama/llama-4*",
  "mistralai/mistral-large-*",
  "thinkingmachines/inkling-2-small",
  "thinkingmachines/inkling-2-mini",
];

export const DEFAULTS: BriefConfig = {
  title: "Untitled naming run",
  costLimitUsd: 5,
  roster: DEFAULT_ROSTER,
  judgeModel: "anthropic/claude-sonnet-*",
  anglesPerModel: 5,
  namesPerCell: 20,
  minLength: 4,
  maxLength: 12,
  avoid: [],
  trademarkClasses: [],
  judgeWeights: { fit: 0.35, memorability: 0.25, radio: 0.2, distinctiveness: 0.2 },
  refineRounds: 2,
  refineTopN: 15,
  maxDomainChecks: 1500,
  trademark: { topN: 30 },
  fullMatrix: false,
  concurrency: { llm: 16, rdap: 8, fastly: 8 },
};

export function parseBrief(markdown: string): Brief {
  const m = markdown.match(/^---\r?\n([\s\S]*?)\r?\n---\r?\n?([\s\S]*)$/);
  const front = m ? ((parseYaml(m[1]!) as Record<string, unknown> | null) ?? {}) : {};
  const prose = (m ? m[2]! : markdown).trim();
  if (!prose) throw new Error("Brief has no prose: describe the company below the frontmatter.");
  const f = front as Partial<BriefConfig>;
  const config: BriefConfig = {
    ...DEFAULTS,
    ...f,
    judgeWeights: { ...DEFAULTS.judgeWeights, ...(f.judgeWeights ?? {}) },
    trademark: { ...DEFAULTS.trademark, ...(f.trademark ?? {}) },
    concurrency: { ...DEFAULTS.concurrency, ...(f.concurrency ?? {}) },
    avoid: (f.avoid ?? []).map(String),
    trademarkClasses: (f.trademarkClasses ?? []).map(Number),
  };
  if (!(config.costLimitUsd > 0)) throw new Error("costLimitUsd must be a positive number");
  return { config, prose };
}

function globToRegex(glob: string): RegExp {
  const escaped = glob
    .replace(/[.+^${}()|[\]\\]/g, "\\$&")
    .replace(/\*/g, ".*")
    .replace(/\?/g, ".");
  return new RegExp(`^${escaped}$`);
}

/** Resolve one roster entry to the newest matching model (variants like ":batch" excluded). */
export function resolveModel<T extends ModelInfo & { created: number }>(pattern: string, models: T[]): T | undefined {
  const exact = models.find((m) => m.id === pattern);
  if (exact) return exact;
  const re = globToRegex(pattern);
  return models.filter((m) => !m.id.includes(":") && re.test(m.id)).sort((a, b) => b.created - a.created)[0];
}
