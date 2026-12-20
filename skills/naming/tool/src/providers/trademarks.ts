import type { TrademarkHit } from "../types.ts";
import type { TrademarkSearch } from "./types.ts";

const tsdrUrl = (serial: string) =>
  `https://tsdr.uspto.gov/#caseNumber=${encodeURIComponent(serial)}&caseType=SERIAL_NO&searchType=statusSearch`;

/** Signa: documented API with identical/fuzzy/phonetic matching and class filters. */
export class SignaSearch implements TrademarkSearch {
  readonly source = "signa" as const;
  private readonly apiKey: string;

  constructor(apiKey: string) {
    this.apiKey = apiKey;
  }

  async search(name: string, classes: number[]): Promise<TrademarkHit[]> {
    const url = new URL("https://api.signa.so/v1/trademarks");
    url.searchParams.set("q", name);
    url.searchParams.set("similarity", "identical,fuzzy,phonetic");
    url.searchParams.set("jurisdictions", "US");
    url.searchParams.set("status_primary", "active,pending");
    if (classes.length) url.searchParams.set("nice_classes", classes.join(","));
    url.searchParams.set("limit", "25");
    const res = await fetch(url, { headers: { Authorization: `Bearer ${this.apiKey}` }, signal: AbortSignal.timeout(30_000) });
    if (!res.ok) throw new Error(`Signa search "${name}" ${res.status}: ${(await res.text()).slice(0, 200)}`);
    const body = (await res.json()) as {
      data?: {
        id: string;
        mark_text?: string;
        status?: { primary?: string };
        nice_classes?: number[];
        owners?: { name?: string }[];
        application_number?: string;
      }[];
    };
    if (!Array.isArray(body.data)) throw new Error(`Signa search "${name}": unexpected response shape`);
    return body.data
      .filter((d) => d.mark_text)
      .map((d) => ({
        mark: d.mark_text!,
        live: d.status?.primary === "active" || d.status?.primary === "pending",
        classes: d.nice_classes ?? [],
        id: d.application_number ?? d.id,
        url: d.application_number ? tsdrUrl(d.application_number) : undefined,
        owner: d.owners?.[0]?.name,
      }));
  }
}

/**
 * The Elasticsearch backend behind tmsearch.uspto.gov. Undocumented: the base URL is
 * read from configuration.json each run, and any change in response shape fails loudly.
 */
export class TmSearch implements TrademarkSearch {
  readonly source = "tmsearch" as const;
  private base: Promise<string> | null = null;
  private last = 0;

  private serviceUrl(): Promise<string> {
    this.base ??= (async () => {
      const res = await fetch("https://tmsearch.uspto.gov/configuration.json", { signal: AbortSignal.timeout(20_000) });
      if (!res.ok) throw new Error(`tmsearch configuration.json ${res.status}`);
      const cfg = (await res.json()) as { serviceUrlSearchElastic?: string };
      if (!cfg.serviceUrlSearchElastic) throw new Error("tmsearch configuration.json has no serviceUrlSearchElastic");
      return cfg.serviceUrlSearchElastic.replace(/\/?$/, "/");
    })().catch((err) => {
      this.base = null; // fetch the configuration again on the next search
      throw err;
    });
    return this.base;
  }

  async search(name: string, classes: number[]): Promise<TrademarkHit[]> {
    // ~1 request per second
    const wait = this.last + 1000 - Date.now();
    this.last = Date.now() + Math.max(0, wait);
    if (wait > 0) await new Promise((r) => setTimeout(r, wait));

    const base = await this.serviceUrl();
    const filter: unknown[] = [{ term: { alive: true } }];
    if (classes.length) {
      filter.push({
        bool: {
          should: classes.map((c) => ({ match_phrase: { internationalClass: `IC ${String(c).padStart(3, "0")}` } })),
          minimum_should_match: 1,
        },
      });
    }
    const query = {
      size: 25,
      query: {
        bool: {
          filter,
          should: [
            { match: { wordmark: { query: name, boost: 3 } } },
            { fuzzy: { wordmark: { value: name.toLowerCase(), fuzziness: "AUTO" } } },
            { match: { wordmarkPseudoText: name } },
          ],
          minimum_should_match: 1,
        },
      },
    };
    const res = await fetch(`${base}tmsearch`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(query),
      signal: AbortSignal.timeout(30_000),
    });
    if (!res.ok) throw new Error(`tmsearch "${name}" ${res.status}: ${(await res.text()).slice(0, 200)}`);
    const body = (await res.json()) as {
      hits?: {
        hits?: {
          id?: string;
          source?: { wordmark?: string | null; alive?: boolean; internationalClass?: string[]; id?: string; ownerName?: string[] };
        }[];
      };
    };
    const hits = body.hits?.hits;
    if (!Array.isArray(hits)) throw new Error("tmsearch response shape changed: expected hits.hits[]");
    return hits
      .filter((h) => h.source?.wordmark)
      .map((h) => {
        const serial = h.source!.id ?? h.id ?? "";
        return {
          mark: h.source!.wordmark!,
          live: h.source!.alive === true,
          classes: (h.source!.internationalClass ?? [])
            .map((c) => Number(c.replace(/\D/g, "")))
            .filter((n) => Number.isFinite(n) && n > 0),
          id: serial,
          url: serial ? tsdrUrl(serial) : undefined,
          owner: h.source!.ownerName?.[0],
        };
      });
  }
}
