import { copyFileSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { type BriefConfig, parseBrief, resolveModel } from "./brief.ts";
import { Budget, budgetPhases } from "./budget.ts";
import { classifyDomain } from "./domains.ts";
import { filterNames, normalizeName } from "./filter.ts";
import { extractNames, parseJsonLoose, salvageNames } from "./parse.ts";
import { type Cell, planMatrix } from "./planner.ts";
import {
  anglesPrompt,
  classesPrompt,
  judgePrompt,
  mergePrompt,
  namesPrompt,
  refinePrompt,
  SCHEMAS,
  SEED_ANGLES,
  SYSTEM,
} from "./prompts.ts";
import type { LlmTask, Providers } from "./providers/types.ts";
import { renderCsv, renderHtml } from "./report.ts";
import { Cache, mapLimit, RunStore } from "./store.ts";
import { classifyTrademark } from "./trademark.ts";
import type { Angle, Candidate, DomainVerdict, JudgeScore, ModelInfo, TrademarkVerdict } from "./types.ts";

export interface RunOptions {
  briefPath?: string;
  runDir: string;
  cacheDir: string;
  providers: Providers;
  log: (msg: string) => void;
  resume?: boolean;
  fullMatrix?: boolean;
  /** Overrides costLimitUsd; remembered in state.json so a resume keeps it (a resume may raise it). */
  costOverride?: number;
}

export interface ResultRow {
  rank: number;
  name: string;
  domain: string;
  tier: DomainVerdict["tier"];
  verdict: DomainVerdict;
  score?: JudgeScore;
  trademark?: TrademarkVerdict;
  modelCount: number;
  models: string[];
  angles: string[];
  rounds: number[];
  rationales: string[];
}

export interface RunResult {
  runDir: string;
  title: string;
  capUsd: number;
  spentUsd: number;
  rows: ResultRow[];
  angles: Angle[];
  roster: string[];
  judgeModel: string;
  budgetStops: string[];
  disabledModels: string[];
  droppedAngles: string[];
  trademarkSource: string;
  trademarkClasses: number[];
  domainChecksUsed: number;
  notes: string[];
}

interface State {
  phasesDone: string[];
  budgetStops: string[];
  disabledModels: string[];
  notes: string[];
  domainChecksUsed: number;
  domainChecksByRound?: Record<string, number>;
  costLimitUsd?: number;
}

type CellOutcome = { names: Candidate[]; rationales: Record<string, string> } | { failed: true };

const MAX_TOKENS: Record<LlmTask, number> = { angles: 1500, merge: 4000, names: 3000, refine: 3000, judge: 6000, classes: 400 };
const JUDGE_BATCH = 40;
const REASONING_HEADROOM = 6000;

export function estimateCost(model: ModelInfo, user: string, maxTokens: number): number {
  const promptTokens = Math.ceil((SYSTEM.length + user.length) / 3.5);
  return promptTokens * model.promptPrice + maxTokens * model.completionPrice;
}

export async function runPipeline(opts: RunOptions): Promise<RunResult> {
  const { providers, log } = opts;
  const store = new RunStore(opts.runDir);
  if (!opts.resume) {
    if (!opts.briefPath) throw new Error("briefPath is required for a new run");
    copyFileSync(opts.briefPath, store.path("brief.md"));
  } else if (!store.has("brief.md")) {
    throw new Error(`${opts.runDir} has no brief.md: not a run directory`);
  }
  const { config, prose } = parseBrief(readFileSync(store.path("brief.md"), "utf8"));
  if (opts.fullMatrix) config.fullMatrix = true;

  const state: State = store.load<State>("state.json") ?? {
    phasesDone: [],
    budgetStops: [],
    disabledModels: [],
    notes: [],
    domainChecksUsed: 0,
  };
  // stops are per attempt; a resumed run gets a fresh chance
  state.budgetStops = [];
  if (opts.costOverride) state.costLimitUsd = opts.costOverride;
  if (state.costLimitUsd) config.costLimitUsd = state.costLimitUsd;
  const saveState = () => store.save("state.json", { ...state, spentUsd: budget.spent, updatedAt: new Date().toISOString() });
  const note = (msg: string) => {
    if (!state.notes.includes(msg)) state.notes.push(msg);
    log(`note: ${msg}`);
  };
  const done = (phase: string) => state.phasesDone.includes(phase);
  const markDone = (phase: string) => {
    if (!done(phase)) state.phasesDone.push(phase);
    saveState();
  };

  const lengths = { min: config.minLength, max: config.maxLength };
  const budget = new Budget(config.costLimitUsd, budgetPhases(config.refineRounds), store.spentSoFar());
  const lastPhase = config.refineRounds > 0 ? `refine${config.refineRounds}` : "judge";

  // ---- Roster -------------------------------------------------------------------------------
  let roster = store.load<{ models: ModelInfo[]; judge: ModelInfo }>("roster.json");
  if (!roster) {
    const all = await providers.llm.listModels();
    const models: ModelInfo[] = [];
    for (const pattern of config.roster) {
      const m = resolveModel(pattern, all);
      if (!m) note(`No OpenRouter model matches roster entry "${pattern}"; skipped.`);
      else if (!models.some((x) => x.id === m.id)) models.push(stripCreated(m));
    }
    const judge = resolveModel(config.judgeModel, all);
    if (!judge) throw new Error(`Judge model "${config.judgeModel}" not found on OpenRouter`);
    if (models.length < 2) throw new Error("Need at least 2 roster models");
    roster = { models, judge: stripCreated(judge) };
    store.save("roster.json", roster);
  }
  const judgeModel = roster.judge;
  log(`roster: ${roster.models.map((m) => m.id).join(", ")}; judge: ${judgeModel.id}`);

  // ---- LLM call wrapper: budget reservation, retry, model disabling ------------------------
  const failures = new Map<string, number>();
  const activeModels = () => roster!.models.filter((m) => !state.disabledModels.includes(m.id));
  type AskOutcome = { value: unknown } | { reason: "budget" | "failed" | "disabled" };
  const ask = async (phase: string, task: LlmTask, model: ModelInfo, user: string, temperature = 1): Promise<unknown | null> => {
    const out = await askDetailed(phase, task, model, user, temperature);
    return "value" in out ? out.value : null;
  };
  async function askDetailed(phase: string, task: LlmTask, model: ModelInfo, user: string, temperature = 1): Promise<AskOutcome> {
    const schema = SCHEMAS[task === "refine" ? "names" : task];
    for (let attempt = 0; attempt < 2; attempt++) {
      if (state.disabledModels.includes(model.id)) return { reason: "disabled" };
      // a model that can't turn reasoning off needs room to think before it answers
      const maxTokens = MAX_TOKENS[task] + (model.reasoningRequired ? REASONING_HEADROOM : 0);
      const reservation = budget.tryReserve(phase, estimateCost(model, user, maxTokens));
      if (!reservation) {
        if (!state.budgetStops.includes(phase)) {
          state.budgetStops.push(phase);
          log(`budget: ${phase} allowance exhausted ($${budget.spent.toFixed(3)} of $${budget.cap} spent)`);
        }
        return { reason: "budget" };
      }
      try {
        const res = await providers.llm.complete({ task, model, system: SYSTEM, user, schema, maxTokens, temperature });
        reservation.settle(res.costUsd);
        store.logCall({ phase, task, model: model.id, costUsd: res.costUsd, ok: true });
        try {
          return { value: parseJsonLoose(res.text) };
        } catch (parseErr) {
          // a names response cut off at max_tokens still holds usable names
          const salvaged = task === "names" || task === "refine" ? salvageNames(res.text) : [];
          if (salvaged.length) return { value: { names: salvaged.map((name) => ({ name, rationale: "" })) } };
          throw parseErr;
        }
      } catch (err) {
        const cost = (err as { costUsd?: number }).costUsd ?? 0;
        reservation.settle(cost);
        const message = err instanceof Error ? err.message : String(err);
        store.logCall({ phase, task, model: model.id, costUsd: cost, ok: false, error: message.slice(0, 300) });
        if ((err as { reasoningRequired?: boolean }).reasoningRequired) {
          // switch this model to mandatory-reasoning mode for the rest of the run; not a failure
          for (const m of [...roster!.models, roster!.judge]) if (m.id === model.id) m.reasoningRequired = true;
          model.reasoningRequired = true;
          store.save("roster.json", roster);
          log(`${model.id} requires reasoning; retrying with ${REASONING_HEADROOM} extra tokens`);
          attempt--;
          continue;
        }
        if (state.disabledModels.includes(model.id)) return { reason: "disabled" };
        const n = (failures.get(model.id) ?? 0) + 1;
        failures.set(model.id, n);
        log(`warn: ${model.id} ${task} failed (${n}): ${message.slice(0, 160)}`);
        if (n >= 2 && model.id !== judgeModel.id) {
          if (state.disabledModels.includes(model.id)) return { reason: "disabled" };
          state.disabledModels.push(model.id);
          note(`${model.id} failed twice and was skipped for the rest of the run.`);
          saveState();
          return { reason: "disabled" };
        }
      }
    }
    return { reason: "failed" };
  }

  // ---- Phase 1: angles ----------------------------------------------------------------------
  let angles: Angle[];
  const anglesFile = store.load<{ angles: Angle[] }>("angles.json");
  if (anglesFile) {
    angles = anglesFile.angles;
  } else {
    log(`angles: asking ${activeModels().length} models for ${config.anglesPerModel} angles each`);
    const results = await mapLimit(activeModels(), config.concurrency.llm, async (m) => ({
      model: m.id,
      out: await ask("angles", "angles", m, anglesPrompt(prose, config.anglesPerModel), 1),
    }));
    const proposals: { id: string; model: string; title: string; description: string }[] = [];
    for (const r of results) {
      const list = (r.out as { angles?: { title?: string; description?: string }[] } | null)?.angles ?? [];
      for (const a of list) {
        if (a.title) proposals.push({ id: `p${proposals.length + 1}`, model: r.model, title: a.title, description: a.description ?? "" });
      }
    }
    const seeds: Angle[] = SEED_ANGLES.map((s) => ({ ...s, proposedBy: ["seed"] }));
    let merged: Angle[] = [];
    if (proposals.length > 0) {
      const out = (await ask("angles", "merge", judgeModel, mergePrompt(prose, proposals, SEED_ANGLES), 0.3)) as {
        angles?: { title?: string; description?: string; sources?: string[] }[];
      } | null;
      if (out?.angles?.length) {
        merged = out.angles
          .filter((a) => a.title)
          .map((a, i) => ({
            id: `m${i + 1}`,
            title: a.title!,
            description: a.description ?? "",
            proposedBy: [...new Set((a.sources ?? []).map((s) => proposals.find((p) => p.id === s)?.model).filter((x): x is string => !!x))],
          }));
      } else {
        note("Angle merge failed; using raw model proposals deduped by title.");
        const seen = new Set<string>();
        for (const p of proposals) {
          const key = p.title.toLowerCase();
          if (seen.has(key)) continue;
          seen.add(key);
          merged.push({ id: `m${merged.length + 1}`, title: p.title, description: p.description, proposedBy: [p.model] });
        }
      }
    }
    // seeds first: they are always included and are kept first if the budget forces cuts
    angles = [...seeds, ...merged];
    if (results.every((r) => r.out === null)) {
      // nothing came back (budget or failures): run on seeds now, but let a resume ask again
      note("No model proposed angles; this attempt used the seed angles only.");
    } else {
      store.save("angles.json", { proposals, angles });
      markDone("angles");
    }
  }
  log(`angles: ${angles.length} (${angles.filter((a) => a.proposedBy[0] !== "seed").length} from models)`);

  // ---- Phase 2: plan ------------------------------------------------------------------------
  const angleById = new Map(angles.map((a) => [a.id, a]));
  let plan = store.load<{ cells: Cell[]; estimatedCost: number; droppedAngles: string[] }>("plan.json");
  if (!plan) {
    plan = planMatrix({
      angles,
      models: activeModels(),
      budgetUsd: budget.allowance("fanout"),
      cellCost: (m, a) => estimateCost(m, namesPrompt(prose, a, config.namesPerCell, lengths), MAX_TOKENS.names),
      fullMatrix: config.fullMatrix,
    });
    store.save("plan.json", plan);
    if (plan.droppedAngles.length) note(`Budget too small for every angle; dropped ${plan.droppedAngles.length} angle(s).`);
  }
  log(`plan: ${plan.cells.length} cells, est. ≤ $${plan.estimatedCost.toFixed(3)}`);

  // ---- Phase 3: fan-out ---------------------------------------------------------------------
  const runCells = async (phase: string, file: string, cells: Cell[], round: number, prompt: (a: Angle) => string, task: LlmTask) => {
    const outcomes = store.load<Record<string, CellOutcome>>(file) ?? {};
    const todo = cells.filter((c) => !outcomes[`${c.angleId}|${c.model}`]);
    if (todo.length) log(`${phase}: ${todo.length} generation calls`);
    await mapLimit(todo, config.concurrency.llm, async (c) => {
      const model = roster!.models.find((m) => m.id === c.model);
      const angle = angleById.get(c.angleId);
      if (!model || !angle) return;
      const res = await askDetailed(phase, task, model, prompt(angle));
      if (!("value" in res)) {
        // a budget stop leaves the cell open so a resumed run (maybe with a higher cap) can try again
        if (res.reason !== "budget") outcomes[`${c.angleId}|${c.model}`] = { failed: true };
        return;
      }
      const out = res.value;
      const rationales: Record<string, string> = {};
      const raw = (out as { names?: { name?: string; rationale?: string }[] }).names;
      for (const n of Array.isArray(raw) ? raw : []) if (n?.name && n.rationale) rationales[normalizeName(n.name)] = n.rationale;
      outcomes[`${c.angleId}|${c.model}`] = {
        names: extractNames(out).map((name) => ({ name, model: model.id, angle: angle.id, round })),
        rationales,
      };
      store.save(file, outcomes);
    });
    store.save(file, outcomes);
    const complete = cells.every((c) => outcomes[`${c.angleId}|${c.model}`]);
    return { outcomes, complete };
  };

  const fan = await runCells("fanout", "cells.json", plan.cells, 0, (a) => namesPrompt(prose, a, config.namesPerCell, lengths), "names");
  if (fan.complete) markDone("fanout");

  // ---- Shared state across rounds -------------------------------------------------------------
  const allCandidates: Candidate[] = [];
  const rationales = new Map<string, string[]>();
  const absorb = (outcomes: Record<string, CellOutcome>) => {
    for (const o of Object.values(outcomes)) {
      if ("failed" in o) continue;
      allCandidates.push(...o.names);
      for (const [n, r] of Object.entries(o.rationales)) rationales.set(n, [...(rationales.get(n) ?? []), r]);
    }
  };
  absorb(fan.outcomes);

  const domainCache = new Cache<DomainVerdict>(join(opts.cacheDir, "domains.json"), 7);
  const domains = store.load<Record<string, DomainVerdict>>("domains.json") ?? {};
  const judged = store.load<Record<string, JudgeScore>>("judge.json") ?? {};
  const filterOpts = { minLength: config.minLength, maxLength: config.maxLength, avoid: config.avoid };

  // round 0 may use 70% of the domain-check cap; refine rounds share the rest
  const round0Checks = Math.floor(config.maxDomainChecks * (config.refineRounds > 0 ? 0.7 : 1));
  const checkLimit = (round: number) =>
    round === 0 ? round0Checks : round0Checks + Math.floor(((config.maxDomainChecks - round0Checks) * round) / config.refineRounds);

  const checkDomains = async (names: { name: string; modelCount: number }[], round: number) => {
    const todo = names.filter((n) => !domains[n.name]).sort((a, b) => b.modelCount - a.modelCount);
    const live: string[] = [];
    for (const n of todo) {
      const cached = domainCache.get(`${n.name}.com`);
      if (cached) domains[n.name] = cached;
      else live.push(n.name);
    }
    const byRound = (state.domainChecksByRound ??= {});
    const usedThroughRound = Object.entries(byRound)
      .filter(([r]) => Number(r) <= round)
      .reduce((acc, [, n]) => acc + n, 0);
    const allowed = Math.max(0, checkLimit(round) - usedThroughRound);
    if (live.length > allowed) {
      note(`Domain check cap reached in ${round === 0 ? "the first pass" : `refine round ${round}`}: ${live.length - allowed} lower-consensus name(s) not checked (maxDomainChecks ${config.maxDomainChecks}).`);
    }
    const batch = live.slice(0, allowed);
    if (batch.length) log(`domains: checking ${batch.length} .com names (${todo.length - live.length} cached)`);
    const rdap = await mapLimit(batch, config.concurrency.rdap, (n) => providers.domains.rdap(`${n}.com`));
    await mapLimit(batch, config.concurrency.fastly, async (n, i) => {
      const r = rdap[i]!;
      let fastly = null;
      try {
        fastly = await providers.domains.fastly(`${n}.com`, r.status === "registered" ? "estimate" : "precise");
      } catch (err) {
        note(`Fastly lookups failed for some names (first: ${(err as Error).message.slice(0, 120)}).`);
      }
      // both sources failed: store nothing, so a later pass or a resume checks the name again
      if (r.status === "error" && !fastly) return;
      const verdict = classifyDomain(`${n}.com`, r, fastly);
      domains[n] = verdict;
      // only a two-source verdict is worth reusing across runs
      if (r.status !== "error" && fastly) domainCache.set(`${n}.com`, verdict);
    });
    state.domainChecksUsed += batch.length;
    byRound[round] = (byRound[round] ?? 0) + batch.length;
    domainCache.flush();
    store.save("domains.json", domains);
    saveState();
  };

  const weights = config.judgeWeights;
  const weightSum = weights.fit + weights.memorability + weights.radio + weights.distinctiveness || 1;
  const judgeNames = async (phase: string, names: { name: string; modelCount: number }[]) => {
    const todo = names
      .filter((n) => !judged[n.name] && (domains[n.name]?.tier === "available" || domains[n.name]?.tier === "buyable"))
      .sort((a, b) => tierRank(domains[a.name]!) - tierRank(domains[b.name]!) || b.modelCount - a.modelCount)
      .map((n) => n.name);
    const batches: string[][] = [];
    for (let i = 0; i < todo.length; i += JUDGE_BATCH) batches.push(todo.slice(i, i + JUDGE_BATCH));
    if (batches.length) log(`judge: scoring ${todo.length} survivors in ${batches.length} batch(es)`);
    await mapLimit(batches, 4, async (batch) => {
      const out = (await ask(phase, "judge", judgeModel, judgePrompt(prose, batch), 0.2)) as { scores?: Partial<JudgeScore>[] } | null;
      for (const s of out?.scores ?? []) {
        const name = normalizeName(s.name ?? "");
        if (!batch.includes(name)) continue;
        const clamp = (v: unknown) => Math.max(1, Math.min(10, Number(v) || 1));
        const score = {
          name,
          fit: clamp(s.fit),
          memorability: clamp(s.memorability),
          radio: clamp(s.radio),
          distinctiveness: clamp(s.distinctiveness),
          trademarkRisk: !!s.trademarkRisk,
          rationale: String(s.rationale ?? ""),
        };
        const total =
          (score.fit * weights.fit + score.memorability * weights.memorability + score.radio * weights.radio + score.distinctiveness * weights.distinctiveness) /
          weightSum;
        judged[name] = { ...score, total: Math.round(total * 100) / 100 };
      }
      store.save("judge.json", judged);
    });
    store.save("judge.json", judged);
    return todo.every((n) => judged[n]);
  };

  // ---- Phase 4–6: filter, domains, judge (round 0) --------------------------------------------
  const round0 = filterNames(allCandidates, filterOpts);
  log(`filter: ${allCandidates.length} raw → ${round0.length} unique names`);
  await checkDomains(round0, 0);
  if (await judgeNames("judge", round0)) markDone("judge");

  // ---- Phase 7: refine rounds -------------------------------------------------------------------
  for (let r = 1; r <= config.refineRounds; r++) {
    const phase = `refine${r}`;
    const file = `${phase}-cells.json`;
    let refinePlan = store.load<{ cells: Cell[]; winners: string[] }>(`${phase}-plan.json`);
    const ranked = () =>
      Object.values(judged)
        .filter((s) => domains[s.name]?.tier === "available" || domains[s.name]?.tier === "buyable")
        .sort((a, b) => b.total - a.total);
    if (!refinePlan) {
      const winners = ranked().slice(0, config.refineTopN);
      if (winners.length === 0) {
        note(`Refine round ${r} skipped: no judged survivors to build on.`);
        break;
      }
      const angleOfName = new Map<string, string>();
      for (const c of allCandidates) {
        const n = normalizeName(c.name);
        if (!angleOfName.has(n)) angleOfName.set(n, c.angle);
      }
      const sourceAngle = (name: string) => angleOfName.get(name);
      const angleIds = [...new Set(winners.map((w) => sourceAngle(w.name)).filter((a): a is string => !!a && angleById.has(a)))];
      const refineAngles = angleIds.map((id) => angleById.get(id)!);
      const winnersFor = (a: Angle) => winners.filter((w) => sourceAngle(w.name) === a.id);
      const plan = planMatrix({
        angles: refineAngles,
        models: activeModels(),
        // keep ~40% of the round's allowance for judging what it produces
        budgetUsd: budget.allowance(phase) * 0.6,
        cellCost: (m, a) => estimateCost(m, refinePrompt(prose, a, config.namesPerCell, winnersFor(a), [], lengths), MAX_TOKENS.refine + 300),
      });
      refinePlan = { cells: plan.cells, winners: winners.map((w) => w.name) };
      store.save(`${phase}-plan.json`, refinePlan);
    }
    const winnerSet = new Set(refinePlan.winners);
    const taken = Object.values(domains)
      .filter((d) => d.tier === "taken")
      .slice(0, 40)
      .map((d) => d.domain.replace(/\.com$/, ""));
    const winnerAngles = new Map<string, Set<string>>();
    for (const c of allCandidates) {
      const n = normalizeName(c.name);
      if (winnerSet.has(n)) winnerAngles.set(n, (winnerAngles.get(n) ?? new Set()).add(c.angle));
    }
    const winnersByAngle = (a: Angle) =>
      [...winnerSet]
        .filter((n) => winnerAngles.get(n)?.has(a.id))
        .map((n) => ({ name: n, rationale: judged[n]?.rationale ?? "" }));
    const res = await runCells(phase, file, refinePlan.cells, r, (a) => refinePrompt(prose, a, config.namesPerCell, winnersByAngle(a), taken, lengths), "refine");
    const seenBefore = new Set(allCandidates.map((c) => normalizeName(c.name)));
    absorb(res.outcomes);
    const fresh = filterNames(
      allCandidates.filter((c) => c.round === r),
      { ...filterOpts, exclude: seenBefore },
    );
    log(`${phase}: ${fresh.length} new unique names`);
    await checkDomains(fresh, r);
    const judgedAll = await judgeNames(phase, fresh);
    if (res.complete && judgedAll) markDone(phase);
  }

  // ---- Phase 8: trademarks ------------------------------------------------------------------
  const trademarks = store.load<Record<string, TrademarkVerdict>>("trademarks.json") ?? {};
  let classes = config.trademarkClasses;
  if (classes.length === 0) {
    const saved = store.load<{ classes: number[] }>("classes.json");
    if (saved) classes = saved.classes;
    else {
      const out = (await ask(lastPhase, "classes", judgeModel, classesPrompt(prose), 0)) as { classes?: number[] } | null;
      classes = (out?.classes ?? []).map(Number).filter((c) => c >= 1 && c <= 45);
      if (out) store.save("classes.json", { classes, inferred: true });
      note(classes.length ? `Trademark classes inferred by the judge: ${classes.join(", ")}.` : "Could not infer trademark classes; searched all classes.");
    }
  }
  const tmCache = new Cache<TrademarkVerdict>(join(opts.cacheDir, "trademarks.json"), 30);
  const topForTm = Object.values(judged)
    .filter((s) => domains[s.name]?.tier === "available" || domains[s.name]?.tier === "buyable")
    .sort((a, b) => b.total - a.total)
    .slice(0, config.trademark.topN)
    .map((s) => s.name)
    .filter((n) => !trademarks[n]);
  if (topForTm.length) log(`trademarks: searching ${topForTm.length} names via ${providers.trademarks.source}`);
  await mapLimit(topForTm, providers.trademarks.source === "tmsearch" ? 1 : 3, async (name) => {
    const key = `${providers.trademarks.source}:${name}:${[...classes].sort().join(",")}`;
    const cached = tmCache.get(key);
    if (cached) {
      trademarks[name] = cached;
      return;
    }
    try {
      const hits = await providers.trademarks.search(name, classes);
      const v = { ...classifyTrademark(name, hits, classes), source: providers.trademarks.source };
      trademarks[name] = v;
      tmCache.set(key, v);
    } catch (err) {
      note(`Trademark search failed for some names (first: ${(err as Error).message.slice(0, 140)}).`);
    }
  });
  tmCache.flush();
  store.save("trademarks.json", trademarks);
  markDone("trademarks");

  // ---- Phase 9: report ------------------------------------------------------------------------
  const merged = filterNames(allCandidates, filterOpts);
  const rows: ResultRow[] = merged
    .filter((n) => domains[n.name])
    .map((n) => ({
      rank: 0,
      name: n.name,
      domain: `${n.name}.com`,
      tier: domains[n.name]!.tier,
      verdict: domains[n.name]!,
      score: judged[n.name],
      trademark: trademarks[n.name],
      modelCount: n.modelCount,
      models: [...new Set(n.sources.map((s) => s.model))],
      angles: [...new Set(n.sources.map((s) => angleById.get(s.angle)?.title ?? s.angle))],
      rounds: [...new Set(n.sources.map((s) => s.round))].sort(),
      rationales: rationales.get(n.name) ?? [],
    }))
    .sort(
      (a, b) =>
        tierRank(a.verdict) - tierRank(b.verdict) ||
        Number(a.trademark?.level === "conflict") - Number(b.trademark?.level === "conflict") ||
        (b.score?.total ?? -1) - (a.score?.total ?? -1) ||
        b.modelCount - a.modelCount ||
        a.name.localeCompare(b.name),
    );
  rows.forEach((r, i) => (r.rank = i + 1));

  const result: RunResult = {
    runDir: opts.runDir,
    title: config.title,
    capUsd: config.costLimitUsd,
    spentUsd: Math.round(budget.spent * 1e6) / 1e6,
    rows,
    angles,
    roster: roster.models.map((m) => m.id),
    judgeModel: judgeModel.id,
    budgetStops: state.budgetStops,
    disabledModels: state.disabledModels,
    droppedAngles: plan.droppedAngles.map((id) => angleById.get(id)?.title ?? id),
    trademarkSource: providers.trademarks.source,
    trademarkClasses: classes,
    domainChecksUsed: state.domainChecksUsed,
    notes: state.notes,
  };
  store.writeText("report.html", renderHtml(result));
  store.writeText("results.csv", renderCsv(rows));
  saveState();
  log(`done: ${rows.length} names checked, $${result.spentUsd.toFixed(4)} of $${config.costLimitUsd} spent → ${store.path("report.html")}`);
  return result;
}

function tierRank(v: DomainVerdict): number {
  if (v.tier === "available") return v.confirmed ? 0 : 1;
  if (v.tier === "buyable") return 2;
  if (v.tier === "unknown") return 3;
  return 4;
}

function stripCreated<T extends ModelInfo>(m: T): ModelInfo {
  return {
    id: m.id,
    promptPrice: m.promptPrice,
    completionPrice: m.completionPrice,
    supportsStructured: m.supportsStructured,
    supportsReasoning: m.supportsReasoning,
  };
}

export type { BriefConfig };
