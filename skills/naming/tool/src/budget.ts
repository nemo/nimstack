export interface PhaseShare {
  phase: string;
  share: number;
}

const round = (n: number) => Math.round(n * 1e6) / 1e6;

/**
 * Budget split: 5% angles, 60% fan-out, 15% judge, 20% refine.
 * Half the judge share pays for the initial judge pass; the other half is split across
 * refine rounds (each round generates and judges). With no refine rounds, fan-out gets
 * the refine share and the judge phase gets the whole judge share.
 */
export function budgetPhases(refineRounds: number): PhaseShare[] {
  if (refineRounds <= 0) {
    return [
      { phase: "angles", share: 0.05 },
      { phase: "fanout", share: 0.8 },
      { phase: "judge", share: 0.15 },
    ];
  }
  const perRound = round((0.2 + 0.075) / refineRounds);
  return [
    { phase: "angles", share: 0.05 },
    { phase: "fanout", share: 0.6 },
    { phase: "judge", share: 0.075 },
    ...Array.from({ length: refineRounds }, (_, i) => ({ phase: `refine${i + 1}`, share: perRound })),
  ];
}

export interface Reservation {
  settle(actualCost: number): void;
  release(): void;
}

/**
 * Tracks spend against a hard cap. A phase may spend its cumulative share (its own plus
 * every earlier phase's) minus everything already spent or reserved, so unspent money rolls
 * forward. Callers reserve an upper-bound estimate before a call and settle the actual cost.
 */
export class Budget {
  spent = 0;
  private reserved = 0;
  readonly cap: number;
  private readonly cumulative = new Map<string, number>();

  constructor(cap: number, phases: PhaseShare[], alreadySpent = 0) {
    this.cap = cap;
    this.spent = alreadySpent;
    let acc = 0;
    for (const p of phases) {
      acc += p.share;
      this.cumulative.set(p.phase, Math.min(1, acc));
    }
  }

  get exhausted(): boolean {
    return this.spent >= this.cap - 1e-9;
  }

  get remaining(): number {
    return Math.max(0, this.cap - this.spent - this.reserved);
  }

  allowance(phase: string): number {
    const share = this.cumulative.get(phase);
    if (share === undefined) throw new Error(`Unknown budget phase: ${phase}`);
    return Math.max(0, Math.min(this.cap * share, this.cap) - this.spent - this.reserved);
  }

  tryReserve(phase: string, estimate: number): Reservation | null {
    if (this.exhausted) return null;
    if (estimate > this.allowance(phase) + 1e-9) return null;
    this.reserved += estimate;
    let done = false;
    const finish = (cost: number) => {
      if (done) return;
      done = true;
      this.reserved -= estimate;
      this.spent += cost;
    };
    return { settle: (cost) => finish(cost), release: () => finish(0) };
  }

  /** Record a cost that wasn't reserved (e.g. a retry's actual cost). */
  charge(cost: number): void {
    this.spent += cost;
  }
}
