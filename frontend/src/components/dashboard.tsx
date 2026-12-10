import { useEffect, useState } from "react";
import { CalendarDays, ChevronLeft, ChevronRight, CircleAlert, Flame, Scale } from "lucide-react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { accountApi, accountErrorMessage, type DailyScore, type WeeklyScore } from "@/lib/account";

const bandLabel = { on_track: "On track", close: "Close", off_track: "Off track" } as const;
const bandVariant = { on_track: "default", close: "secondary", off_track: "outline" } as const;

function isoToday() {
  return new Date().toISOString().slice(0, 10);
}

function shiftDate(value: string, days: number) {
  const date = new Date(`${value}T12:00:00`);
  date.setDate(date.getDate() + days);
  return date.toISOString().slice(0, 10);
}

function formatDate(value: string) {
  return new Intl.DateTimeFormat(undefined, { weekday: "short", day: "numeric", month: "short" })
    .format(new Date(`${value}T12:00:00`));
}

function ProgressRow({ label, value, target, unit }: { label: string; value: number | null | undefined; target: number; unit: string }) {
  const percent = value == null ? 0 : Math.min(140, (value / target) * 100);
  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex items-baseline justify-between gap-3 text-sm">
        <span>{label}</span>
        <span className="tabular-nums text-muted-foreground">
          {value == null ? "not reported" : `${Math.round(value)} / ${Math.round(target)} ${unit}`}
        </span>
      </div>
      <div className="h-2 overflow-hidden rounded-full bg-secondary" role="img"
        aria-label={value == null ? `${label} not reported` : `${Math.round(percent)} percent of target`}>
        <div className={`h-full rounded-full ${percent > 110 ? "bg-destructive" : "bg-foreground"}`}
          style={{ width: `${value == null ? 0 : Math.max(2, percent)}%` }} />
      </div>
    </div>
  );
}

export function Dashboard() {
  const [date, setDate] = useState(isoToday);
  const [daily, setDaily] = useState<DailyScore | null>(null);
  const [weekly, setWeekly] = useState<WeeklyScore | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    void Promise.all([
      accountApi.daily(date, controller.signal),
      accountApi.weekly(date, controller.signal),
    ]).then(
      ([day, week]) => {
        if (controller.signal.aborted) return;
        setDaily(day);
        setWeekly(week);
      },
      (failure: unknown) => {
        if (!controller.signal.aborted) setError(accountErrorMessage(failure));
      },
    ).finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [date]);

  if (error) {
    return (
      <div className="mx-auto w-full max-w-5xl px-4 py-8 sm:px-6">
        <Alert variant="destructive">
          <CircleAlert aria-hidden="true" />
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      </div>
    );
  }

  return (
    <div className="mx-auto flex w-full max-w-5xl flex-col gap-5 px-4 py-8 sm:px-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-medium tracking-tight">Daily score</h1>
          <p className="text-sm text-muted-foreground">Totals and targets come from the API, not from this page.</p>
        </div>
        <div className="flex items-center gap-2">
          <Button variant="outline" size="icon-sm" aria-label="Previous day" onClick={() => setDate((value) => shiftDate(value, -1))}>
            <ChevronLeft aria-hidden="true" />
          </Button>
          <Button variant="outline" size="sm" onClick={() => setDate(isoToday())}>
            <CalendarDays aria-hidden="true" /> Today
          </Button>
          <Button variant="outline" size="icon-sm" aria-label="Next day" onClick={() => setDate((value) => shiftDate(value, 1))}>
            <ChevronRight aria-hidden="true" />
          </Button>
        </div>
      </div>

      {loading || !daily || !weekly ? (
        <div className="grid gap-5 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
          <Skeleton className="h-72" />
          <Skeleton className="h-72" />
        </div>
      ) : (
        <>
          <div className="grid gap-5 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
            <Card>
              <CardHeader>
                <CardTitle>{formatDate(daily.date)}</CardTitle>
                <CardDescription>{daily.has_meals ? `${daily.meals.length} meal${daily.meals.length === 1 ? "" : "s"} logged` : "No meals logged yet"}</CardDescription>
              </CardHeader>
              <CardContent className="flex flex-col gap-4">
                <ProgressRow label="Energy" value={daily.totals.kcal} target={daily.targets.kcal} unit="kcal" />
                <ProgressRow label="Protein" value={daily.totals.protein_g} target={daily.targets.protein_g} unit="g" />
                <ProgressRow label="Carbohydrate" value={daily.totals.carb_g} target={daily.targets.carb_g} unit="g" />
                <ProgressRow label="Fat" value={daily.totals.fat_g} target={daily.targets.fat_g} unit="g" />
                <ProgressRow label="Fibre" value={daily.totals.fibre_g} target={daily.targets.fibre_g} unit="g" />
                {daily.remaining.kcal != null && (
                  <p className="text-sm text-muted-foreground">
                    {daily.remaining.kcal >= 0 ? `${Math.round(daily.remaining.kcal)} kcal remaining` : `${Math.round(Math.abs(daily.remaining.kcal))} kcal over target`}
                  </p>
                )}
                {daily.notes.length > 0 && (
                  <ul className="list-disc space-y-1 pl-5 text-xs leading-relaxed text-muted-foreground">
                    {daily.notes.map((note) => <li key={note}>{note}</li>)}
                  </ul>
                )}
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle>Score</CardTitle>
                <CardDescription>Energy 35 · protein 25 · fibre 20 · balance 10 · coverage 10</CardDescription>
              </CardHeader>
              <CardContent className="flex flex-col gap-4">
                <div className="flex items-end gap-3">
                  <span className="text-5xl font-semibold tabular-nums">{Math.round(daily.score)}</span>
                  <Badge variant={bandVariant[daily.band]}>{bandLabel[daily.band]}</Badge>
                </div>
                <ul className="flex flex-col gap-2">
                  {daily.components.map((item) => (
                    <li key={item.key} className="flex flex-col gap-1">
                      <div className="flex items-baseline justify-between text-xs">
                        <span>{item.label}</span>
                        <span className="tabular-nums text-muted-foreground">{item.points}/{item.max_points}</span>
                      </div>
                      <div className="h-1.5 overflow-hidden rounded-full bg-secondary">
                        <div className="h-full rounded-full bg-foreground" style={{ width: `${(item.points / item.max_points) * 100}%` }} />
                      </div>
                    </li>
                  ))}
                </ul>
              </CardContent>
            </Card>
          </div>

          <div className="grid gap-5 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
            <Card>
              <CardHeader>
                <CardTitle>Meals</CardTitle>
                <CardDescription>Each row is a saved analysis.</CardDescription>
              </CardHeader>
              <CardContent>
                {daily.meals.length === 0 ? (
                  <p className="text-sm text-muted-foreground">Analyse a meal photo to add today&apos;s first meal.</p>
                ) : (
                  <ul className="divide-y">
                    {daily.meals.map((meal) => (
                      <li key={meal.id} className="flex flex-wrap items-center justify-between gap-2 py-3 first:pt-0 last:pb-0">
                        <div className="flex items-center gap-2">
                          <Flame aria-hidden="true" className="size-4 text-muted-foreground" />
                          <span className="text-sm font-medium capitalize">{meal.meal_type}</span>
                          <span className="text-xs text-muted-foreground">
                            {new Date(meal.eaten_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
                          </span>
                        </div>
                        <div className="flex items-center gap-3 text-sm tabular-nums">
                          <span>{meal.kcal_p50 == null ? "energy unknown" : `${Math.round(meal.kcal_p50)} kcal`}</span>
                          <span className="text-xs text-muted-foreground">{meal.n_components} items</span>
                        </div>
                      </li>
                    ))}
                  </ul>
                )}
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle>This week</CardTitle>
                <CardDescription>{formatDate(weekly.start)} – {formatDate(weekly.end)}</CardDescription>
              </CardHeader>
              <CardContent className="flex flex-col gap-4">
                <div className="flex items-end gap-1.5" aria-label="Daily scores for the week">
                  {weekly.days.map((day) => (
                    <div key={day.date} className="flex flex-1 flex-col items-center gap-1">
                      <div className="flex h-24 w-full items-end rounded-sm bg-secondary" title={`${day.date}: ${Math.round(day.score)}`}>
                        <div className={`w-full rounded-sm ${day.has_meals ? "bg-foreground" : "bg-transparent"}`}
                          style={{ height: `${Math.max(day.has_meals ? 4 : 0, day.score)}%` }} />
                      </div>
                      <span className="text-[10px] text-muted-foreground">{new Date(`${day.date}T12:00:00`).toLocaleDateString(undefined, { weekday: "narrow" })}</span>
                    </div>
                  ))}
                </div>
                <dl className="grid grid-cols-2 gap-3 text-sm">
                  <div>
                    <dt className="text-xs text-muted-foreground">Average score</dt>
                    <dd className="text-lg font-semibold tabular-nums">{Math.round(weekly.average_score)}</dd>
                  </div>
                  <div>
                    <dt className="text-xs text-muted-foreground">Adherence days</dt>
                    <dd className="flex items-center gap-1 text-lg font-semibold tabular-nums"><Scale aria-hidden="true" className="size-4" />{weekly.adherence_days}/7</dd>
                  </div>
                  <div>
                    <dt className="text-xs text-muted-foreground">Logged days</dt>
                    <dd className="text-lg font-semibold tabular-nums">{weekly.logged_days}</dd>
                  </div>
                  <div>
                    <dt className="text-xs text-muted-foreground">Streak</dt>
                    <dd className="text-lg font-semibold tabular-nums">{weekly.streak}</dd>
                  </div>
                </dl>
              </CardContent>
            </Card>
          </div>
        </>
      )}
    </div>
  );
}
