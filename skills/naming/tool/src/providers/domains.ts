import type { FastlyResult, RdapResult } from "../types.ts";
import type { DomainChecker } from "./types.ts";

const RDAP_COM = "https://rdap.verisign.com/com/v1/domain/";
const FASTLY_STATUS = "https://api.fastly.com/domain-management/v1/tools/status";

export class LiveDomainChecker implements DomainChecker {
  private readonly fastlyToken: string;

  constructor(fastlyToken: string) {
    this.fastlyToken = fastlyToken;
  }

  async rdap(domain: string): Promise<RdapResult> {
    for (let attempt = 0; attempt < 3; attempt++) {
      try {
        const res = await fetch(RDAP_COM + encodeURIComponent(domain), {
          headers: { Accept: "application/rdap+json" },
          signal: AbortSignal.timeout(15_000),
        });
        if (res.status === 404) return { status: "unregistered" };
        if (res.ok) return { status: "registered" };
        if (res.status === 429 || res.status >= 500) {
          await sleep(1000 * 2 ** attempt);
          continue;
        }
        return { status: "error" };
      } catch {
        await sleep(500 * 2 ** attempt);
      }
    }
    return { status: "error" };
  }

  async fastly(domain: string, scope: "precise" | "estimate"): Promise<FastlyResult> {
    const url = new URL(FASTLY_STATUS);
    url.searchParams.set("domain", domain);
    if (scope === "estimate") url.searchParams.set("scope", "estimate");
    for (let attempt = 0; ; attempt++) {
      const res = await fetch(url, { headers: { "Fastly-Key": this.fastlyToken }, signal: AbortSignal.timeout(35_000) });
      if ((res.status === 429 || res.status >= 500) && attempt < 2) {
        await sleep(1000 * 2 ** attempt);
        continue;
      }
      if (!res.ok) throw new Error(`Fastly status ${domain} ${res.status}: ${(await res.text()).slice(0, 200)}`);
      // prices arrive as strings ("7295.00")
      const body = (await res.json()) as { status?: string; offers?: { vendor?: string; price?: number | string; currency?: string }[] };
      return {
        status: body.status ?? "unknown",
        offers: (body.offers ?? [])
          .map((o) => ({ vendor: o.vendor ?? "unknown", price: Number(o.price), currency: o.currency ?? "USD" }))
          .filter((o) => Number.isFinite(o.price) && o.price > 0),
        scope,
      };
    }
  }
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
