import type { DomainVerdict, FastlyResult, RdapResult } from "./types.ts";

const UNAVAILABLE = ["reserved", "claimed", "disallowed", "dpml", "invalid", "pending"];
const AFTERMARKET = ["marketed", "priced", "transferable", "expiring", "deleting"];

/**
 * Combine RDAP (free, authoritative on "registered") with Fastly Domain Research
 * (premium/reserved flags and aftermarket offers) into one tier.
 */
export function classifyDomain(domain: string, rdap: RdapResult | null, fastly: FastlyResult | null): DomainVerdict {
  const tags = new Set((fastly?.status ?? "").split(/\s+/).filter(Boolean));
  const has = (...values: string[]) => values.some((v) => tags.has(v));
  const premium = has("premium");
  const cheapest = [...(fastly?.offers ?? [])].sort((a, b) => a.price - b.price)[0];
  const price = cheapest ? { amount: cheapest.price, currency: cheapest.currency, vendor: cheapest.vendor } : undefined;
  const base = { domain, rdap, fastly, premium, price };

  const registered = rdap?.status === "registered" || (rdap?.status !== "unregistered" && has("active", "parked"));
  const unregistered = rdap?.status === "unregistered" || (rdap?.status !== "registered" && has("inactive"));

  if (registered) {
    if (has(...AFTERMARKET) || (fastly?.offers.length ?? 0) > 0) return { ...base, tier: "buyable", confirmed: !!fastly };
    return { ...base, tier: "taken", confirmed: !!fastly || rdap?.status === "registered" };
  }
  if (unregistered) {
    if (premium) return { ...base, tier: "buyable", confirmed: true };
    if (has(...UNAVAILABLE)) return { ...base, tier: "taken", confirmed: true };
    const agrees = has("inactive") && rdap?.status === "unregistered";
    return { ...base, tier: "available", confirmed: agrees };
  }
  return { ...base, tier: "unknown", confirmed: false };
}
