import type { ModelInfo } from "../types.ts";
import type { Llm, LlmCall, LlmResult } from "./types.ts";

const BASE = "https://openrouter.ai/api/v1";

interface OpenRouterModel {
  id: string;
  created: number;
  pricing: { prompt: string; completion: string };
  supported_parameters?: string[];
}

export class OpenRouterLlm implements Llm {
  private readonly apiKey: string;

  constructor(apiKey: string) {
    this.apiKey = apiKey;
  }

  async listModels(): Promise<(ModelInfo & { created: number })[]> {
    const res = await fetch(`${BASE}/models`, { signal: AbortSignal.timeout(30_000) });
    if (!res.ok) throw new Error(`OpenRouter /models failed: ${res.status} ${await res.text()}`);
    const body = (await res.json()) as { data: OpenRouterModel[] };
    return body.data.map((m) => ({
      id: m.id,
      created: m.created,
      promptPrice: Number(m.pricing.prompt) || 0,
      completionPrice: Number(m.pricing.completion) || 0,
      supportsStructured: !!m.supported_parameters?.includes("structured_outputs"),
      supportsReasoning: !!m.supported_parameters?.includes("reasoning"),
    }));
  }

  async complete(call: LlmCall): Promise<LlmResult> {
    // decided once per request: concurrent calls may flip the model's flag mid-flight
    const reasoningOff = !call.model.reasoningRequired;
    const body: Record<string, unknown> = {
      model: call.model.id,
      messages: [
        { role: "system", content: call.system },
        { role: "user", content: call.user },
      ],
      max_tokens: call.maxTokens,
      temperature: call.temperature ?? 1,
      usage: { include: true },
    };
    if (call.schema && call.model.supportsStructured) {
      body.response_format = {
        type: "json_schema",
        json_schema: { name: call.schema.name, strict: true, schema: call.schema.schema },
      };
    }
    // Reasoning models otherwise spend the whole max_tokens thinking and return no answer.
    // Turn it off where allowed; where it's mandatory, keep it low (the caller adds token room).
    if (call.model.supportsReasoning) {
      body.reasoning = reasoningOff ? { effort: "none", exclude: true } : { effort: "low", exclude: true };
    }

    let res: Response;
    let text: string;
    // rate limits and provider hiccups are transient: back off instead of counting a failure
    for (let attempt = 0; ; attempt++) {
      res = await fetch(`${BASE}/chat/completions`, {
        method: "POST",
        headers: {
          Authorization: `Bearer ${this.apiKey}`,
          "Content-Type": "application/json",
          "X-Title": "naming-tool",
        },
        body: JSON.stringify(body),
        signal: AbortSignal.timeout(180_000),
      });
      text = await res.text();
      if ((res.status === 429 || res.status >= 500) && attempt < 3) {
        await new Promise((r) => setTimeout(r, 2000 * 2 ** attempt + Math.random() * 1000));
        continue;
      }
      break;
    }
    if (!res.ok) {
      const err = new Error(`OpenRouter ${call.model.id} ${res.status}: ${text.slice(0, 300)}`);
      if (res.status === 400 && /reasoning/i.test(text) && reasoningOff) {
        throw Object.assign(err, { reasoningRequired: true });
      }
      throw err;
    }
    const json = JSON.parse(text) as {
      choices?: { message?: { content?: string } }[];
      usage?: { cost?: number; prompt_tokens?: number; completion_tokens?: number };
      error?: { message?: string };
    };
    if (json.error) throw new Error(`OpenRouter ${call.model.id}: ${json.error.message}`);
    const choice = (json.choices?.[0] ?? {}) as { message?: { content?: string }; finish_reason?: string };
    const content = choice.message?.content ?? "";
    const usage = json.usage ?? {};
    const costUsd =
      typeof usage.cost === "number"
        ? usage.cost
        : (usage.prompt_tokens ?? 0) * call.model.promptPrice + (usage.completion_tokens ?? 0) * call.model.completionPrice;
    if (!content.trim()) {
      throw Object.assign(new Error(`OpenRouter ${call.model.id}: empty response (finish_reason ${choice.finish_reason ?? "?"})`), { costUsd });
    }
    return { text: content, costUsd };
  }
}
