import type { Angle } from "./types.ts";

export const SYSTEM =
  "You are a senior brand-naming strategist. You produce distinctive, ownable company names. " +
  "You always answer with JSON only, matching the requested shape exactly.";

const briefBlock = (prose: string) => `<brief>\n${prose}\n</brief>`;

export const SEED_ANGLES: Omit<Angle, "proposedBy">[] = [
  { id: "seed-coined", title: "Coined words", description: "Invented, pronounceable words with no prior meaning (Kodak, Zillow)." },
  { id: "seed-compound", title: "Compounds", description: "Two short real words fused into one (Facebook, Mailchimp)." },
  { id: "seed-metaphor", title: "Metaphor", description: "A real word or image that evokes the core benefit indirectly (Amazon, Slack)." },
  { id: "seed-altered", title: "Altered spelling", description: "A real word with a twist: dropped vowel, swapped letter, added suffix (Flickr, Lyft)." },
  { id: "seed-roots", title: "Foreign and classical roots", description: "Latin, Greek or other roots blended into a new word (Novartis, Verizon)." },
  { id: "seed-descriptive", title: "Suggestive descriptive", description: "Hints at what the company does without being generic (Dropbox, Instacart)." },
];

export const anglesPrompt = (prose: string, n: number) => `${briefBlock(prose)}

Propose ${n} distinct naming angles for this company: creative territories or strategies a namer could mine.
Each angle needs a short title and a one-sentence description that tells another namer exactly what kind of names to produce.
Make them different from each other and specific to this brief, not generic naming advice.

Return JSON: {"angles":[{"title":"...","description":"..."}]}`;

export const mergePrompt = (prose: string, proposals: { id: string; title: string; description: string }[], seeds: typeof SEED_ANGLES) => `${briefBlock(prose)}

Several namers proposed naming angles (ids in brackets):
${proposals.map((p) => `[${p.id}] ${p.title}: ${p.description}`).join("\n")}

These seed angles are already included, so do not repeat them:
${seeds.map((s) => `- ${s.title}: ${s.description}`).join("\n")}

Merge the proposals into 12 to 20 distinct angles. Combine near-duplicates, keep the most specific wording, and drop
any that overlap a seed angle. For each merged angle list the ids of every proposal it absorbed in "sources".

Return JSON: {"angles":[{"title":"...","description":"...","sources":["p1","p4"]}]}`;

export interface Lengths {
  min: number;
  max: number;
}

export const namesPrompt = (prose: string, angle: Angle, n: number, len: Lengths = { min: 4, max: 12 }) => `${briefBlock(prose)}

Naming angle: ${angle.title}: ${angle.description}

Generate ${n} candidate company names using this angle. Rules:
- one word, letters only, ${len.min} to ${len.max} characters, easy to say and spell after hearing it once
- the .com must plausibly be unregistered: avoid common dictionary words on their own, favour coined, blended or altered forms
- no names of well-known existing companies
- vary the structure; don't produce ${n} versions of one idea

Keep each rationale under 8 words.

Return JSON: {"names":[{"name":"...","rationale":"under 8 words"}]}`;

export const refinePrompt = (
  prose: string,
  angle: Angle,
  n: number,
  winners: { name: string; rationale: string }[],
  taken: string[],
  len: Lengths = { min: 4, max: 12 },
) => `${briefBlock(prose)}

Naming angle: ${angle.title}: ${angle.description}

These names scored best so far and their .com is available or buyable:
${winners.map((w) => `- ${w.name}: ${w.rationale}`).join("\n")}

These were already taken as .com, so steer away from these shapes (common words, short obvious blends):
${taken.join(", ") || "(none)"}

Generate ${n} NEW names in the spirit of the winners: same feel and structures, different words. Do not repeat any name above.
Same rules: one word, letters only, ${len.min} to ${len.max} characters, easy to say and spell.

Keep each rationale under 8 words.

Return JSON: {"names":[{"name":"...","rationale":"under 8 words"}]}`;

export const judgePrompt = (prose: string, names: string[]) => `${briefBlock(prose)}

Score each candidate company name from 1 to 10 on:
- fit: how well it suits this brief's company, audience and tone
- memorability: sticks after one exposure
- radio: someone hearing it once can spell it (radio test), and it's easy to say
- distinctiveness: stands apart from competitors and generic words
Also set trademarkRisk to true if it is identical or very close to a well-known brand or product.
Give a rationale of at most 20 words. Be a tough, calibrated critic: most names should land between 4 and 7.

NAMES: ${JSON.stringify(names)}

Return JSON: {"scores":[{"name":"...","fit":0,"memorability":0,"radio":0,"distinctiveness":0,"trademarkRisk":false,"rationale":"..."}]}`;

export const classesPrompt = (prose: string) => `${briefBlock(prose)}

Which Nice classification classes (1 to 45) would this company most likely file its trademark in? Pick the 1 to 4 most relevant.

Return JSON: {"classes":[9,42],"rationale":"..."}`;

const str = { type: "string" } as const;
const int = { type: "integer" } as const;

export const SCHEMAS = {
  angles: {
    name: "angles",
    schema: {
      type: "object",
      additionalProperties: false,
      required: ["angles"],
      properties: {
        angles: {
          type: "array",
          items: { type: "object", additionalProperties: false, required: ["title", "description"], properties: { title: str, description: str } },
        },
      },
    },
  },
  merge: {
    name: "merged_angles",
    schema: {
      type: "object",
      additionalProperties: false,
      required: ["angles"],
      properties: {
        angles: {
          type: "array",
          items: {
            type: "object",
            additionalProperties: false,
            required: ["title", "description", "sources"],
            properties: { title: str, description: str, sources: { type: "array", items: str } },
          },
        },
      },
    },
  },
  names: {
    name: "names",
    schema: {
      type: "object",
      additionalProperties: false,
      required: ["names"],
      properties: {
        names: {
          type: "array",
          items: { type: "object", additionalProperties: false, required: ["name", "rationale"], properties: { name: str, rationale: str } },
        },
      },
    },
  },
  judge: {
    name: "scores",
    schema: {
      type: "object",
      additionalProperties: false,
      required: ["scores"],
      properties: {
        scores: {
          type: "array",
          items: {
            type: "object",
            additionalProperties: false,
            required: ["name", "fit", "memorability", "radio", "distinctiveness", "trademarkRisk", "rationale"],
            properties: {
              name: str,
              fit: int,
              memorability: int,
              radio: int,
              distinctiveness: int,
              trademarkRisk: { type: "boolean" },
              rationale: str,
            },
          },
        },
      },
    },
  },
  classes: {
    name: "classes",
    schema: {
      type: "object",
      additionalProperties: false,
      required: ["classes", "rationale"],
      properties: { classes: { type: "array", items: int }, rationale: str },
    },
  },
};
