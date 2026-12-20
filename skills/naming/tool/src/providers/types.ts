import type { FastlyResult, ModelInfo, RdapResult, TrademarkHit } from "../types.ts";

export type LlmTask = "angles" | "merge" | "names" | "refine" | "judge" | "classes";

export interface LlmCall {
  task: LlmTask;
  model: ModelInfo;
  system: string;
  user: string;
  schema?: { name: string; schema: Record<string, unknown> };
  maxTokens: number;
  temperature?: number;
}

export interface LlmResult {
  text: string;
  costUsd: number;
}

export interface Llm {
  listModels(): Promise<(ModelInfo & { created: number })[]>;
  complete(call: LlmCall): Promise<LlmResult>;
}

export interface DomainChecker {
  rdap(domain: string): Promise<RdapResult>;
  fastly(domain: string, scope: "precise" | "estimate"): Promise<FastlyResult>;
}

export interface TrademarkSearch {
  source: "signa" | "tmsearch" | "mock";
  search(name: string, classes: number[]): Promise<TrademarkHit[]>;
}

export interface Providers {
  llm: Llm;
  domains: DomainChecker;
  trademarks: TrademarkSearch;
}
