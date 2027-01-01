import { copyFileSync, existsSync, readFileSync } from "node:fs";
import { homedir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { parseArgs } from "node:util";
import { parseBrief, resolveModel } from "./brief.ts";
import { budgetPhases } from "./budget.ts";
import { estimateCost, runPipeline } from "./pipeline.ts";
import { planMatrix } from "./planner.ts";
import { namesPrompt, SEED_ANGLES } from "./prompts.ts";
import { LiveDomainChecker } from "./providers/domains.ts";
import { mockProviders } from "./providers/mock.ts";
import { OpenRouterLlm } from "./providers/openrouter.ts";
import { SignaSearch, TmSearch } from "./providers/trademarks.ts";
import type { Providers } from "./providers/types.ts";
import type { Angle, ModelInfo } from "./types.ts";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..");
// Keys and the domain cache live outside the code folder, so reinstalling or updating
// the tool (e.g. as an installed skill) keeps them.
const HOME = resolve(process.env.NAMING_HOME ?? join(homedir(), ".config", "naming"));

const USAGE = `naming: multi-model company naming with .com and USPTO checks

Usage:
  naming init [brief.md]            write an example brief
  naming plan <brief.md>            show roster, budget split and matrix size (spends nothing)
  naming run <brief.md> [options]   run the full pipeline
  naming resume <runDir> [options]  continue a stopped run (cap reached, crash, Ctrl-C)

Options:
  --out <dir>       parent directory for run folders (default ./runs)
  --cost <usd>      override costLimitUsd from the brief
  --full-matrix     every model on every angle (the cost cap still applies)
  --mock            fake providers: no API keys, no spend

Keys are read from ./.env, then $NAMING_HOME/.env (default ~/.config/naming/.env).
The domain cache lives in $NAMING_HOME/cache.
`;

// Loads every file that exists. loadEnvFile never overrides a variable that is already set, so
// earlier files win, and a project's unrelated ./.env doesn't hide the keys in HOME.
function loadEnv() {
  for (const f of [join(process.cwd(), ".env"), join(HOME, ".env"), join(ROOT, ".env")]) {
    if (existsSync(f)) process.loadEnvFile(f);
  }
}

function liveProviders(): Providers {
  const fastlyKey = process.env.FASTLY_API_KEY ?? process.env.FASTLY_API_TOKEN;
  const missing = [!process.env.OPENROUTER_API_KEY && "OPENROUTER_API_KEY", !fastlyKey && "FASTLY_API_KEY"].filter(Boolean);
  if (missing.length) {
    throw new Error(`Missing ${missing.join(" and ")}. Put them in ${join(HOME, ".env")} or ./.env (see .env.example), or use --mock.`);
  }
  return {
    llm: new OpenRouterLlm(process.env.OPENROUTER_API_KEY!),
    domains: new LiveDomainChecker(fastlyKey!),
    trademarks: process.env.SIGNA_API_KEY ? new SignaSearch(process.env.SIGNA_API_KEY) : new TmSearch(),
  };
}

const slug = (s: string) =>
  s
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "")
    .slice(0, 40) || "run";

const stamp = () => new Date().toISOString().replace(/[-:]/g, "").replace("T", "-").slice(0, 15);

async function plan(briefPath: string, providers: Providers, costOverride?: number) {
  const { config, prose } = parseBrief(readFileSync(briefPath, "utf8"));
  if (costOverride) config.costLimitUsd = costOverride;
  const all = await providers.llm.listModels();
  const models: ModelInfo[] = [];
  console.log(`Roster (${config.roster.length} entries):`);
  for (const pattern of config.roster) {
    const m = resolveModel(pattern, all);
    if (!m) {
      console.log(`  ✗ ${pattern}: no match`);
      continue;
    }
    if (models.some((x) => x.id === m.id)) continue;
    models.push(m);
    console.log(`  ✓ ${m.id.padEnd(42)} $${(m.promptPrice * 1e6).toFixed(2)} / $${(m.completionPrice * 1e6).toFixed(2)} per M tokens`);
  }
  const judge = resolveModel(config.judgeModel, all);
  console.log(`Judge: ${judge?.id ?? `✗ ${config.judgeModel} not found`}\n`);

  console.log(`Budget: $${config.costLimitUsd} (hard cap; unspent phase money rolls forward)`);
  for (const p of budgetPhases(config.refineRounds)) {
    console.log(`  ${p.phase.padEnd(9)} ${(p.share * 100).toFixed(1).padStart(5)}%  $${(p.share * config.costLimitUsd).toFixed(3)}`);
  }

  // Angles aren't known until the run asks the models, so assume the seeds plus ~14 merged angles.
  const angles: Angle[] = [
    ...SEED_ANGLES.map((s) => ({ ...s, proposedBy: ["seed"] })),
    ...Array.from({ length: 14 }, (_, i) => ({
      id: `m${i + 1}`,
      title: `Model angle ${i + 1}`,
      description: "A naming territory proposed by the models for this brief.",
      proposedBy: [models[i % models.length]?.id ?? ""],
    })),
  ];
  const fanoutBudget = config.costLimitUsd * budgetPhases(config.refineRounds).slice(0, 2).reduce((a, p) => a + p.share, 0);
  const matrix = planMatrix({
    angles,
    models,
    budgetUsd: fanoutBudget,
    cellCost: (m, a) => estimateCost(m, namesPrompt(prose, a, config.namesPerCell, { min: config.minLength, max: config.maxLength }), 3000),
    fullMatrix: config.fullMatrix,
  });
  const full = angles.length * models.length;
  console.log(
    `\nFan-out (assuming ${angles.length} angles): ${matrix.cells.length} of ${full} cells, ` +
      `≤ $${matrix.estimatedCost.toFixed(3)} worst case, ~${matrix.cells.length * config.namesPerCell} raw names`,
  );
  if (matrix.droppedAngles.length) console.log(`  ${matrix.droppedAngles.length} angle(s) would be dropped for budget`);
  const perModel = models.map((m) => `${m.id.split("/")[1]}×${matrix.cells.filter((c) => c.model === m.id).length}`);
  console.log(`  ${perModel.join("  ")}`);
  console.log(
    `\nRefine rounds: ${config.refineRounds} (top ${config.refineTopN} seed each) · domain checks ≤ ${config.maxDomainChecks} · USPTO top ${config.trademark.topN}` +
      ` via ${providers.trademarks.source}`,
  );
  console.log("Cost figures are upper bounds (full max_tokens); real spend is usually much lower.");
}

async function main() {
  const { values, positionals } = parseArgs({
    allowPositionals: true,
    options: {
      out: { type: "string" },
      cost: { type: "string" },
      "full-matrix": { type: "boolean" },
      mock: { type: "boolean" },
      help: { type: "boolean", short: "h" },
    },
  });
  const [cmd, target] = positionals;
  if (values.help || !cmd) {
    console.log(USAGE);
    return;
  }
  loadEnv();
  const providers = () => (values.mock ? mockProviders() : liveProviders());
  const cost = values.cost ? Number(values.cost) : undefined;
  const log = (m: string) => console.log(`[${new Date().toISOString().slice(11, 19)}] ${m}`);
  // mock verdicts must never land in the cache live runs read
  const cacheDir = join(HOME, "cache", values.mock ? "mock" : "live");

  switch (cmd) {
    case "init": {
      const dest = resolve(target ?? "brief.md");
      if (existsSync(dest)) throw new Error(`${dest} already exists`);
      copyFileSync(join(ROOT, "examples", "brief.example.md"), dest);
      console.log(`Wrote ${dest}. Edit it, then: naming plan ${target ?? "brief.md"}`);
      return;
    }
    case "plan": {
      if (!target) throw new Error("naming plan <brief.md>");
      // listing models and prices needs no API key
      const p = values.mock ? mockProviders() : { ...mockProviders(), llm: new OpenRouterLlm(process.env.OPENROUTER_API_KEY ?? ""), trademarks: process.env.SIGNA_API_KEY ? new SignaSearch(process.env.SIGNA_API_KEY) : new TmSearch() };
      await plan(resolve(target), p, cost);
      return;
    }
    case "run": {
      if (!target) throw new Error("naming run <brief.md>");
      const briefPath = resolve(target);
      const { config } = parseBrief(readFileSync(briefPath, "utf8"));
      const runDir = resolve(values.out ?? "runs", `${stamp()}-${slug(config.title)}${values.mock ? "-mock" : ""}`);
      log(`run dir: ${runDir}`);
      await runPipeline({ briefPath, runDir, cacheDir, providers: providers(), log, fullMatrix: values["full-matrix"], costOverride: cost });
      return;
    }
    case "resume": {
      if (!target) throw new Error("naming resume <runDir>");
      await runPipeline({ runDir: resolve(target), cacheDir, providers: providers(), log, resume: true, fullMatrix: values["full-matrix"], costOverride: cost });
      return;
    }
    default:
      console.log(USAGE);
      process.exitCode = 1;
  }
}

main().catch((err) => {
  console.error(`error: ${err instanceof Error ? err.message : String(err)}`);
  process.exitCode = 1;
});
