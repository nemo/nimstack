export interface Candidate {
  name: string;
  model: string;
  angle: string;
  round: number;
}

export interface FilteredName {
  name: string;
  sources: Candidate[];
  modelCount: number;
}

export interface Angle {
  id: string;
  title: string;
  description: string;
  proposedBy: string[]; // model ids, or "seed"
}

export interface ModelInfo {
  id: string;
  promptPrice: number; // USD per token
  completionPrice: number; // USD per token
  supportsStructured: boolean;
  supportsReasoning: boolean;
  /** Learned at run time: the endpoint refuses to turn reasoning off. */
  reasoningRequired?: boolean;
}

export type DomainTier = "available" | "buyable" | "taken" | "unknown";

export interface RdapResult {
  status: "registered" | "unregistered" | "error";
}

export interface FastlyOffer {
  vendor: string;
  price: number;
  currency: string;
}

export interface FastlyResult {
  status: string; // space-delimited status values
  offers: FastlyOffer[];
  scope: "precise" | "estimate";
}

export interface DomainVerdict {
  domain: string;
  tier: DomainTier;
  confirmed: boolean; // true when a second source agrees
  premium: boolean;
  price?: { amount: number; currency: string; vendor: string };
  rdap: RdapResult | null;
  fastly: FastlyResult | null;
}

export interface JudgeScore {
  name: string;
  fit: number;
  memorability: number;
  radio: number;
  distinctiveness: number;
  trademarkRisk: boolean;
  rationale: string;
  total: number;
}

export interface TrademarkHit {
  mark: string;
  live: boolean;
  classes: number[];
  id: string;
  url?: string;
  owner?: string;
}

export type TrademarkLevel = "clear" | "flag" | "conflict";

export interface TrademarkVerdict {
  name: string;
  level: TrademarkLevel;
  hits: TrademarkHit[];
  source: "signa" | "tmsearch" | "mock";
}
