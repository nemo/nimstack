import type { Angle, ModelInfo } from "./types.ts";

export interface Cell {
  angleId: string;
  model: string;
  estCost: number;
}

export interface Plan {
  cells: Cell[];
  estimatedCost: number;
  droppedAngles: string[];
}

export interface PlanInput {
  angles: Angle[]; // in priority order: earlier angles are kept first
  models: ModelInfo[];
  budgetUsd: number;
  /** Upper-bound cost estimate for one generation call. */
  cellCost: (model: ModelInfo, angle: Angle) => number;
  minModelsPerAngle?: number;
  fullMatrix?: boolean;
}

const isClaude = (id: string) => id.startsWith("anthropic/");

/**
 * Size the angles × models matrix to fit the fan-out budget.
 * 1. Coverage: every angle gets `minModelsPerAngle` models, including at least one
 *    non-Claude model and one that didn't propose the angle. If even that doesn't fit,
 *    the lowest-priority angles are dropped.
 * 2. Fill: leftover budget adds cells to the angle with the fewest models, choosing the
 *    least-used model, then the cheapest.
 */
export function planMatrix(input: PlanInput): Plan {
  const { angles, models, budgetUsd, minModelsPerAngle = 2, fullMatrix = false } = input;
  const memo = new Map<string, number>();
  const cellCost = (m: ModelInfo, a: Angle) => {
    const key = `${m.id}|${a.id}`;
    let v = memo.get(key);
    if (v === undefined) memo.set(key, (v = input.cellCost(m, a)));
    return v;
  };

  if (fullMatrix) {
    const cells = angles.flatMap((a) => models.map((m) => ({ angleId: a.id, model: m.id, estCost: cellCost(m, a) })));
    return { cells, estimatedCost: sum(cells), droppedAngles: [] };
  }

  let kept = [...angles];
  let cells: Cell[] = [];
  while (kept.length > 0) {
    cells = coverage(kept, models, cellCost, minModelsPerAngle);
    if (sum(cells) <= budgetUsd + 1e-9) break;
    kept = kept.slice(0, -1);
  }
  if (kept.length === 0) cells = [];
  const droppedAngles = angles.slice(kept.length).map((a) => a.id);

  // Fill pass.
  for (;;) {
    const remaining = budgetUsd - sum(cells);
    const usage = usageCounts(cells, models);
    const perAngle = new Map(kept.map((a) => [a.id, cells.filter((c) => c.angleId === a.id).length]));
    const options: (Cell & { angleIdx: number })[] = [];
    kept.forEach((a, angleIdx) => {
      const taken = new Set(cells.filter((c) => c.angleId === a.id).map((c) => c.model));
      for (const m of models) {
        if (taken.has(m.id)) continue;
        const estCost = cellCost(m, a);
        if (estCost <= remaining + 1e-9) options.push({ angleId: a.id, model: m.id, estCost, angleIdx });
      }
    });
    if (options.length === 0) break;
    options.sort(
      (x, y) =>
        perAngle.get(x.angleId)! - perAngle.get(y.angleId)! ||
        usage.get(x.model)! - usage.get(y.model)! ||
        x.estCost - y.estCost ||
        x.angleIdx - y.angleIdx ||
        x.model.localeCompare(y.model),
    );
    const { angleIdx: _, ...pick } = options[0]!;
    cells.push(pick);
  }

  return { cells, estimatedCost: sum(cells), droppedAngles };
}

function coverage(
  angles: Angle[],
  models: ModelInfo[],
  cellCost: PlanInput["cellCost"],
  minModels: number,
): Cell[] {
  const cells: Cell[] = [];
  for (const a of angles) {
    const chosen: ModelInfo[] = [];
    const usage = usageCounts(cells, models);
    const rank = (pool: ModelInfo[]) =>
      [...pool].sort(
        (x, y) => usage.get(x.id)! - usage.get(y.id)! || cellCost(x, a) - cellCost(y, a) || x.id.localeCompare(y.id),
      );
    const want = Math.min(minModels, models.length);
    for (let i = 0; i < want; i++) {
      const pool = models.filter((m) => !chosen.some((c) => c.id === m.id));
      const needNonClaude = !chosen.some((m) => !isClaude(m.id));
      const needNonProposer = !chosen.some((m) => !a.proposedBy.includes(m.id));
      const preferred = pool.filter(
        (m) => (!needNonClaude || !isClaude(m.id)) && (!needNonProposer || !a.proposedBy.includes(m.id)),
      );
      const fallback = pool.filter((m) => (needNonClaude && !isClaude(m.id)) || (needNonProposer && !a.proposedBy.includes(m.id)));
      const pick = rank(preferred)[0] ?? rank(fallback)[0] ?? rank(pool)[0];
      if (!pick) break;
      chosen.push(pick);
      usage.set(pick.id, usage.get(pick.id)! + 1);
    }
    for (const m of chosen) cells.push({ angleId: a.id, model: m.id, estCost: cellCost(m, a) });
  }
  return cells;
}

function usageCounts(cells: Cell[], models: ModelInfo[]): Map<string, number> {
  const usage = new Map(models.map((m) => [m.id, 0]));
  for (const c of cells) usage.set(c.model, (usage.get(c.model) ?? 0) + 1);
  return usage;
}

const sum = (cells: Cell[]) => cells.reduce((acc, c) => acc + c.estCost, 0);
