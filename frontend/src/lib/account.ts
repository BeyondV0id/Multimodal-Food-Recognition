import { z } from "zod";

const nullableNumber = z.number().nullable().optional();
const targets = z.object({
  kcal: z.number(), protein_g: z.number(), carb_g: z.number(), fat_g: z.number(),
  fibre_g: z.number(), bmr: z.number(), tdee: z.number(), version: z.string(),
  notes: z.array(z.string()).default([]),
});
const user = z.object({
  id: z.string(), email: z.string(), display_name: z.string(), role: z.string(), created_at: z.string(),
});
const profile = z.object({
  sex: z.enum(["female", "male", "other"]),
  birth_year: z.number(), age: z.number(),
  height_cm: z.number(), weight_kg: z.number(),
  activity_level: z.enum(["sedentary", "light", "moderate", "active", "very_active"]),
  goal: z.enum(["lose", "maintain", "gain"]),
  diet_pattern: z.enum(["omnivore", "vegetarian", "vegan", "eggetarian", "pescatarian"]),
  allergies: z.array(z.string()), dislikes: z.array(z.string()),
  medical_notes: z.string().nullable(), timezone: z.string(), targets,
});
const session = z.object({ authenticated: z.boolean(), user: user.nullish(), profile: profile.nullish() });
const totals = z.object({
  kcal: nullableNumber, protein_g: nullableNumber, carb_g: nullableNumber,
  fat_g: nullableNumber, fibre_g: nullableNumber,
});
const meal = z.object({
  id: z.string(), analysis_id: z.string(), eaten_at: z.string(), meal_type: z.string(),
  kcal_p50: nullableNumber, protein_g: nullableNumber, carb_g: nullableNumber,
  fat_g: nullableNumber, fibre_g: nullableNumber, confidence: nullableNumber,
  n_components: z.number().default(0), n_matched: z.number().default(0),
});
const component = z.object({
  key: z.string(), label: z.string(), points: z.number(), max_points: z.number(), note: z.string(),
});
const daily = z.object({
  date: z.string(), has_meals: z.boolean(), totals, targets, remaining: totals, percent: totals,
  score: z.number(), band: z.enum(["on_track", "close", "off_track"]),
  components: z.array(component), meals: z.array(meal), coverage: z.number(), confidence: z.number(),
  notes: z.array(z.string()).default([]),
});
const weeklyDay = z.object({
  date: z.string(), has_meals: z.boolean(), kcal: nullableNumber, protein_g: nullableNumber,
  score: z.number(), band: z.string(),
});
const weekly = z.object({
  start: z.string(), end: z.string(), targets, days: z.array(weeklyDay),
  average_score: z.number(), total_kcal: nullableNumber, adherence_days: z.number(),
  logged_days: z.number(), streak: z.number(), notes: z.array(z.string()).default([]),
});
const planItem = z.object({
  food_id: z.number(), name: z.string(), mass_g: z.number(),
  nutrients: totals, source: z.string(), source_ref: z.string(),
  physical_state: z.string(), reason: z.string().default(""),
});
const planMeal = z.object({ name: z.string(), items: z.array(planItem), totals });
const plan = z.object({
  summary: z.string().default(""), meals: z.array(planMeal), totals,
  coverage: z.number(), issues: z.array(z.string()).default([]),
  status: z.enum(["generated", "needs_review", "fallback"]),
});
const recommendation = z.object({
  id: z.string(), created_at: z.string(), status: z.string(), provider: z.string(),
  model: z.string(), prompt_version: z.string(), targets, plan,
});

export type Session = z.infer<typeof session>;
export type Profile = z.infer<typeof profile>;
export type Targets = z.infer<typeof targets>;
export type DailyScore = z.infer<typeof daily>;
export type WeeklyScore = z.infer<typeof weekly>;
export type Recommendation = z.infer<typeof recommendation>;
export type PlanItem = z.infer<typeof planItem>;

export class AccountError extends Error {
  status: number;
  code?: string;
  constructor(message: string, status: number, code?: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

const problem = z.object({ detail: z.string().optional(), title: z.string().optional(), code: z.string().optional() });

async function call<T>(path: string, schema: z.ZodType<T>, init?: RequestInit): Promise<T> {
  const response = await fetch(path, { cache: "no-store", credentials: "same-origin", ...init });
  const body: unknown = await response.json().catch(() => undefined);
  if (!response.ok) {
    const parsed = problem.safeParse(body);
    throw new AccountError(
      (parsed.success && (parsed.data.detail || parsed.data.title)) || `Request failed (HTTP ${response.status}).`,
      response.status,
      parsed.success ? parsed.data.code : undefined,
    );
  }
  const result = schema.safeParse(body);
  if (!result.success) throw new AccountError("The server returned an unreadable response.", 500);
  return result.data;
}

function json(method: "POST" | "PUT", body: object): RequestInit {
  return { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
}

export type ProfilePayload = {
  sex: string; birth_year: number; height_cm: number; weight_kg: number;
  activity_level: string; goal: string; diet_pattern: string;
  allergies: string[]; dislikes: string[]; medical_notes?: string | null; timezone: string;
};

export const accountApi = {
  session: () => call("/v1/auth/session", session),
  register: (email: string, password: string, display_name: string) =>
    call("/v1/auth/register", session, json("POST", { email, password, display_name })),
  login: (email: string, password: string) =>
    call("/v1/auth/login", session, json("POST", { email, password })),
  async logout() {
    const response = await fetch("/v1/auth/logout", { method: "POST", credentials: "same-origin" });
    if (!response.ok) throw new AccountError("Could not sign out.", response.status);
  },
  profile: () => call("/v1/account/profile", profile),
  saveProfile: (payload: ProfilePayload) => call("/v1/account/profile", profile, json("PUT", payload)),
  daily: (date?: string, signal?: AbortSignal) =>
    call(`/v1/scores/daily${date ? `?date=${date}` : ""}`, daily, { signal }),
  weekly: (end?: string, signal?: AbortSignal) =>
    call(`/v1/scores/weekly${end ? `?end=${end}` : ""}`, weekly, { signal }),
  recommend: () => call("/v1/recommendations", recommendation, { method: "POST" }),
  latestPlan: () => call("/v1/recommendations/latest", recommendation),
};

export function accountErrorMessage(error: unknown) {
  return error instanceof Error ? error.message : "The request could not be completed.";
}
