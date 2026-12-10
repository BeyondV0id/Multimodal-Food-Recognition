import { z } from "zod";

const amount = z.number().nullish();
const fraction = z.number().min(0).max(1);
const source = z.enum(["IFCT2017", "USDA_FDC", "CUSTOM"]);
const nutrients = z.object({ kcal: amount, protein_g: amount, carb_g: amount, fat_g: amount, fibre_g: amount });
const component = z.object({
  ord: z.int(),
  label: z.string(),
  display_label: z.string(),
  bbox_norm: z.tuple([z.number(), z.number(), z.number(), z.number()]),
  food: z.object({ food_id: z.int(), name: z.string(), source, source_ref: z.string(), physical_state: z.string() }).nullish(),
  mass_g: amount,
  mass_range: z.object({ low: z.number(), high: z.number() }).nullish(),
  portion: z.object({ method: z.string(), anchor: z.string().nullish(), volume_ml: amount, density_g_ml: amount }).nullish(),
  nutrients,
  nutrition_per_100g: nutrients.nullish(),
  confidence: z.number(),
  confidence_band: z.enum(["high", "medium", "low"]),
  flags: z.array(z.string()).default([]),
  match_type: z.string().optional(),
});
const question = z.object({
  id: z.string(),
  component_ord: z.int().nullish(),
  kind: z.string(),
  prompt: z.string(),
  options: z.array(z.object({ value: z.string(), label: z.string(), delta_kcal: amount })).default([]),
  allow_free_text: z.boolean().default(false),
});
const report = z.object({
  analysis_id: z.string(),
  status: z.enum(["received", "running", "needs_clarification", "complete", "partial", "failed", "rejected"]),
  created_at: z.string(),
  tier: z.enum(["T0", "T1", "T2"]),
  image: z.object({ width: z.int(), height: z.int(), quality: z.number(), quality_flags: z.array(z.string()).default([]) }),
  meal: z.object({
    n_components: z.int(),
    n_matched: z.int(),
    matched_mass_pct: fraction,
    kcal_p10: amount,
    kcal_p50: amount,
    kcal_p90: amount,
    totals: nutrients,
    macro_split: z.object({ protein_pct: z.number(), carb_pct: z.number(), fat_pct: z.number() }).nullish(),
    confidence: fraction,
  }),
  components: z.array(component),
  questions: z.array(question).default([]),
  provenance: z.array(z.object({
    component_ord: z.int(), nutrient: z.string(), value: amount,
    source: z.string(), source_ref: z.string(), note: z.string().nullish(),
  })).default([]),
  limitations: z.array(z.string()).default([]),
  disclaimer: z.string(),
  kb_version: z.string(),
  model: z.string(),
  latency_ms: amount,
});
const meta = z.object({
  provider: z.string(), model: z.string(), mock_mode: z.boolean(), kb_version: z.string(),
  max_upload_mb: z.number().positive().optional(),
  max_chat_message_length: z.number().int().positive(),
  max_chat_history: z.number().int().positive(),
  max_context_length: z.number().int().positive(),
  estimation_method: z.enum(["direct_vlm", "grounded"]),
});
const foodSearch = z.object({ results: z.array(z.object({
  food_id: z.int(), name: z.string(), category: z.string(), physical_state: z.string(),
  kcal_per_100g: amount, source, source_ref: z.string(),
})) });
const problem = z.object({ title: z.string().optional(), detail: z.string().optional() });
const health = z.object({ ok: z.boolean(), checks: z.object({ db: z.string(), provider: z.string() }) });
export const chatFocus = z.object({
  component_ords: z.array(z.int().nonnegative()),
  metric: z.enum(["all", "kcal", "protein_g", "carb_g", "fat_g", "fibre_g", "mass_g"]),
});
const chatReply = z.object({ answer: z.string(), focus: chatFocus });
const generalReply = z.object({ answer: z.string() });
export const foodStates = ["any", "raw", "cooked", "fried", "gravy", "liquid", "mixed"] as const;
export type FoodState = (typeof foodStates)[number];

export type AnalysisReport = z.infer<typeof report>;
export type MealComponent = z.infer<typeof component>;
export type ClarificationQuestion = z.infer<typeof question>;
export type ProviderMetadata = z.infer<typeof meta>;
export type FoodSearchResult = z.infer<typeof foodSearch>["results"][number];
export type Correction = { food_id?: number; label?: string; mass_g?: number };
export type ClarificationAnswer = { question_id: string; value: string };
export type ReportUpdate = (request: () => Promise<AnalysisReport>) => Promise<void>;
export type MealChatReply = z.infer<typeof chatReply>;
export type ChatExchange = { question: string; answer: string };

async function request(path: string, options?: RequestInit): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(path, { cache: "no-store", credentials: "same-origin", ...options });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new Error("Could not reach the nutrition API. Check that the server is running.");
  }
  if (!response.ok) {
    const payload: unknown = await response.json().catch(() => undefined);
    if (path === "/healthz") {
      const status = health.safeParse(payload);
      if (status.success) {
        const { db, provider } = status.data.checks;
        if (db !== "ok") throw new Error(`Nutrition database: ${db}.`);
        throw new Error(`${provider}.`);
      }
    }
    const parsed = problem.safeParse(payload);
    const message = parsed.success && (parsed.data.detail || parsed.data.title);
    throw new Error(message || `The nutrition API returned HTTP ${response.status}. Try again.`);
  }
  return response;
}

async function read<T>(path: string, schema: z.ZodType<T>, options?: RequestInit): Promise<T> {
  const response = await request(path, options);
  const body: unknown = await response.json().catch(() => undefined);
  const result = schema.safeParse(body);
  if (!result.success) throw new Error("The nutrition API returned an unreadable response. Try again.");
  return result.data;
}

const analysisPath = (id: string) => `/v1/analyses/${encodeURIComponent(id)}`;

export const mealApi = {
  async meta(signal?: AbortSignal) {
    const [metadata] = await Promise.all([
      read("/v1/meta", meta, { signal }),
      read("/healthz", health, { signal }),
    ]);
    return metadata;
  },
  get: (id: string, signal?: AbortSignal) => read(analysisPath(id), report, { signal }),
  analyze(file: File, context: string) {
    const body = new FormData();
    body.append("image", file);
    if (context.trim()) body.append("context", context.trim());
    return read("/v1/analyses", report, { method: "POST", body });
  },
  clarify(id: string, answers: ClarificationAnswer[], skipRemaining: boolean) {
    return read(`${analysisPath(id)}/clarify`, report, json("POST", { answers, skip_remaining: skipRemaining }));
  },
  ask(id: string, message: string, focus?: MealChatReply["focus"]) {
    return read(`${analysisPath(id)}/chat`, chatReply, json("POST", { message, focus }));
  },
  chat(message: string, history: ChatExchange[]) {
    return read("/v1/chat", generalReply, json("POST", { message, history }));
  },
  correct(id: string, ord: number | undefined, changes: Correction) {
    const path = `${analysisPath(id)}/components`;
    return ord === undefined
      ? read(path, report, json("POST", changes))
      : read(`${path}/${ord}`, report, json("PATCH", changes));
  },
  search(query: string, state: FoodState, signal?: AbortSignal) {
    const params = new URLSearchParams({ q: query, state, limit: "8" });
    return read(`/v1/foods/search?${params}`, foodSearch, { signal });
  },
  async delete(id: string) {
    await request(analysisPath(id), { method: "DELETE" });
  },
};

function json(method: "POST" | "PATCH", body: object): RequestInit {
  return { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
}

export function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : "The request could not be completed. Try again.";
}
