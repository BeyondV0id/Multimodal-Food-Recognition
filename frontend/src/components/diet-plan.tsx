import { useEffect, useState } from "react";
import { CircleAlert, Sparkles, UtensilsCrossed } from "lucide-react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { accountApi, accountErrorMessage, type Recommendation } from "@/lib/account";

const statusLabel = {
  generated: "Model plan, validated",
  needs_review: "Needs review",
  fallback: "Database fallback",
} as const;

export function DietPlan() {
  const [recommendation, setRecommendation] = useState<Recommendation | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    void accountApi.latestPlan().then(
      (value) => { if (!controller.signal.aborted) setRecommendation(value); },
      (failure: unknown) => {
        if (controller.signal.aborted) return;
        if (failure instanceof Error && failure.message.toLowerCase().includes("no diet plan")) return;
        setError(accountErrorMessage(failure));
      },
    ).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, []);

  async function generate() {
    setBusy(true);
    setError(null);
    try {
      setRecommendation(await accountApi.recommend());
    } catch (failure) {
      setError(accountErrorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  if (loading) return <div className="mx-auto w-full max-w-4xl px-4 py-8 sm:px-6"><Skeleton className="h-96" /></div>;

  return (
    <div className="mx-auto flex w-full max-w-4xl flex-col gap-5 px-4 py-8 sm:px-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-medium tracking-tight">Diet plan</h1>
          <p className="text-sm text-muted-foreground">
            The model chooses foods from the verified database; Python computes every nutrient.
          </p>
        </div>
        <Button onClick={generate} disabled={busy}>
          <Sparkles aria-hidden="true" /> {busy ? "Building…" : recommendation ? "Rebuild plan" : "Build plan"}
        </Button>
      </div>

      {error && (
        <Alert variant="destructive">
          <CircleAlert aria-hidden="true" />
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}

      {!recommendation ? (
        <Card>
          <CardContent className="flex flex-col items-center gap-3 py-12 text-center">
            <UtensilsCrossed aria-hidden="true" className="size-8 text-muted-foreground" />
            <p className="text-sm text-muted-foreground">
              No plan yet. Build one from your profile, targets and last seven days of meals.
            </p>
          </CardContent>
        </Card>
      ) : (
        <>
          <Card>
            <CardHeader>
              <div className="flex flex-wrap items-center gap-2">
                <CardTitle>Today&apos;s plan</CardTitle>
                <Badge variant={recommendation.plan.status === "needs_review" ? "outline" : "secondary"}>
                  {statusLabel[recommendation.plan.status]}
                </Badge>
                {recommendation.plan.status === "fallback" && <Badge variant="outline">offline</Badge>}
              </div>
              <CardDescription>{recommendation.plan.summary || "Built from the bundled food database."}</CardDescription>
            </CardHeader>
            <CardContent className="flex flex-col gap-5">
              <div className="grid grid-cols-2 gap-3 rounded-lg bg-secondary/60 p-4 sm:grid-cols-5">
                {[
                  ["Energy", recommendation.plan.totals.kcal, recommendation.targets.kcal, "kcal"],
                  ["Protein", recommendation.plan.totals.protein_g, recommendation.targets.protein_g, "g"],
                  ["Carb", recommendation.plan.totals.carb_g, recommendation.targets.carb_g, "g"],
                  ["Fat", recommendation.plan.totals.fat_g, recommendation.targets.fat_g, "g"],
                  ["Fibre", recommendation.plan.totals.fibre_g, recommendation.targets.fibre_g, "g"],
                ].map(([label, value, target, unit]) => (
                  <div key={String(label)}>
                    <p className="text-xs text-muted-foreground">{label}</p>
                    <p className="text-sm font-semibold tabular-nums">
                      {value == null ? "not reported" : `${Math.round(Number(value))}`}
                      <span className="text-xs font-normal text-muted-foreground"> / {Math.round(Number(target))} {unit}</span>
                    </p>
                  </div>
                ))}
              </div>

              {recommendation.plan.issues.length > 0 && (
                <ul className="list-disc space-y-1 pl-5 text-xs leading-relaxed text-muted-foreground">
                  {recommendation.plan.issues.map((issue) => <li key={issue}>{issue}</li>)}
                </ul>
              )}

              <div className="grid gap-4 sm:grid-cols-2">
                {recommendation.plan.meals.map((meal) => (
                  <div key={meal.name} className="rounded-lg border p-4">
                    <h3 className="mb-3 text-sm font-medium capitalize">{meal.name}</h3>
                    <ul className="flex flex-col gap-3">
                      {meal.items.map((item) => (
                        <li key={`${meal.name}-${item.food_id}`} className="flex flex-col gap-0.5">
                          <div className="flex items-baseline justify-between gap-2">
                            <span className="text-sm">{item.name}</span>
                            <span className="text-xs tabular-nums text-muted-foreground">{Math.round(item.mass_g)} g</span>
                          </div>
                          <p className="text-xs text-muted-foreground">
                            {item.nutrients.kcal == null ? "energy not reported" : `${Math.round(item.nutrients.kcal)} kcal`}
                            {" · "}{item.source} {item.source_ref}
                          </p>
                          {item.reason && <p className="text-xs leading-relaxed text-muted-foreground">{item.reason}</p>}
                        </li>
                      ))}
                    </ul>
                  </div>
                ))}
              </div>
            </CardContent>
          </Card>

          <p className="text-xs leading-relaxed text-muted-foreground">
            Generated by {recommendation.provider} / {recommendation.model} with {recommendation.prompt_version}.
            Every food id was checked against the knowledge base and every nutrient was recomputed in Python.
            This is informational, not medical advice.
          </p>
        </>
      )}
    </div>
  );
}
