import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { Check, Pencil, Plus, Search } from "lucide-react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { errorMessage, foodStates, mealApi, type AnalysisReport, type Correction, type FoodSearchResult, type FoodState, type MealComponent } from "@/lib/api";
import { formatAmount, formatSource, formatTerm } from "@/lib/display";

type SearchState = { kind: "idle" | "searching" } | { kind: "done"; results: FoodSearchResult[] } | { kind: "error"; message: string };

export function ComponentEditor({ analysisId, component, onUpdate }: {
  analysisId: string;
  component?: MealComponent;
  onUpdate: (result: AnalysisReport) => void;
}) {
  const [open, setOpen] = useState(false);
  const adding = !component;
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant={adding ? "outline" : "ghost"} size={adding ? "sm" : "icon-sm"}
          aria-label={adding ? undefined : `Edit ${component.display_label}`}>
          {adding ? <><Plus aria-hidden="true" /> Add Component</> : <Pencil aria-hidden="true" />}
        </Button>
      </DialogTrigger>
      <DialogContent className="editor-dialog">
        <DialogHeader>
          <DialogTitle>{adding ? "Add a component" : `Edit ${component.display_label}`}</DialogTitle>
          <DialogDescription>Choose a database food or enter a label. If you know the serving weight, you can enter it in grams.</DialogDescription>
        </DialogHeader>
        {open && <EditorForm analysisId={analysisId} component={component} onUpdate={(result) => { onUpdate(result); setOpen(false); }} />}
      </DialogContent>
    </Dialog>
  );
}

function EditorForm({ analysisId, component, onUpdate }: {
  analysisId: string; component?: MealComponent; onUpdate: (result: AnalysisReport) => void;
}) {
  const [query, setQuery] = useState("");
  const [foodState, setFoodState] = useState<FoodState>("any");
  const [search, setSearch] = useState<SearchState>({ kind: "idle" });
  const [selected, setSelected] = useState<FoodSearchResult | null>(null);
  const [label, setLabel] = useState("");
  const [mass, setMass] = useState(component?.mass_g?.toString() ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const term = query.trim();
    if (!term) return;
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      setSearch({ kind: "searching" });
      void mealApi.search(term, foodState, controller.signal).then(
        ({ results }) => { if (!controller.signal.aborted) setSearch({ kind: "done", results }); },
        (failure: unknown) => {
          if (!controller.signal.aborted) setSearch({ kind: "error", message: errorMessage(failure) });
        },
      );
    }, 250);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [query, foodState]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const changes: Correction = {};
    if (selected && selected.food_id !== component?.food?.food_id) changes.food_id = selected.food_id;
    if (label.trim()) changes.label = label.trim();
    if (mass.trim()) {
      const value = Number(mass);
      if (!Number.isFinite(value) || value <= 0 || value > 3000) {
        setError("Enter a serving weight greater than 0 and no greater than 3,000 g.");
        return;
      }
      if (value !== component?.mass_g) changes.mass_g = value;
    }
    if (!component && changes.food_id === undefined && changes.label === undefined) {
      setError("Choose a food from the database or enter its label.");
      return;
    }
    if (Object.keys(changes).length === 0) {
      setError("Change at least one field to save this component.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      onUpdate(await mealApi.correct(analysisId, component?.ord, changes));
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="flex min-w-0 flex-col gap-4" onSubmit={(event) => void submit(event)} aria-busy={busy}>
      <div className="flex flex-col gap-2">
        <Label htmlFor="food-query">Database food</Label>
        <div className="flex gap-2">
          <div className="relative flex-1">
            <Search className="pointer-events-none absolute top-2.5 left-3 text-muted-foreground" size={15} aria-hidden="true" />
            <Input id="food-query" className="pl-9" type="search" value={query} maxLength={120} placeholder={selected?.name ?? "Search by food name"} disabled={busy}
              onChange={(event) => { setQuery(event.target.value); setSearch({ kind: "idle" }); }} />
          </div>
          <select
            aria-label="Physical state"
            value={foodState}
            disabled={busy}
            onChange={(event) => setFoodState(event.target.value as FoodState)}
            className="h-9 rounded-md border border-input bg-transparent px-2.5 text-sm shadow-xs focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50 disabled:opacity-50"
          >
            {foodStates.map((state) => (
              <option key={state} value={state}>{state === "any" ? "Any state" : formatTerm(state)}</option>
            ))}
          </select>
        </div>
        {selected && (
          <div className="flex items-center gap-2 rounded-lg bg-secondary px-3 py-2 text-sm">
            <Check size={16} aria-hidden="true" /><span className="min-w-0 flex-1 break-words">{selected.name}</span>
            <Button type="button" size="sm" variant="ghost" onClick={() => setSelected(null)} disabled={busy}>Clear</Button>
          </div>
        )}
        {search.kind === "searching" && <p role="status" className="text-sm text-muted-foreground">Searching foods</p>}
        {search.kind === "error" && <p role="alert" className="text-sm text-destructive">{search.message}</p>}
        {search.kind === "done" && (
          search.results.length ? (
            <ul className="max-h-44 overflow-auto rounded-lg border border-border">
              {search.results.map((item) => (
                <li key={item.food_id} className="border-b border-border last:border-0">
                  <button type="button" className="food-result" disabled={busy} onClick={() => {
                    setSelected(item); setQuery(""); setSearch({ kind: "idle" });
                  }}>
                    <span className="font-bold">{item.name}</span>
                    <span className="text-xs text-muted-foreground">
                      {formatTerm(item.physical_state)} · {formatSource(item.source)}
                      {item.kcal_per_100g != null ? ` · ${formatAmount(item.kcal_per_100g)} kcal/100g` : ""}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          ) : <p role="status" className="text-sm text-muted-foreground">No foods found. Try a different name.</p>
        )}
      </div>

      <div className="grid gap-4 sm:grid-cols-2">
        <div className="flex min-w-0 flex-col gap-2">
          <Label htmlFor="food-label">Food label <span className="font-normal text-muted-foreground">(optional)</span></Label>
          <Input id="food-label" value={label} onChange={(event) => setLabel(event.target.value)} placeholder={component?.display_label ?? "e.g. Cucumber salad"} maxLength={120} disabled={busy} />
        </div>
        <div className="flex min-w-0 flex-col gap-2">
          <Label htmlFor="food-mass">Serving weight (g)</Label>
          <Input id="food-mass" value={mass} onChange={(event) => setMass(event.target.value)} type="number" min="0" max="3000" step="any" placeholder="Optional" disabled={busy} />
        </div>
      </div>
      {error && <Alert variant="destructive"><AlertDescription>{error}</AlertDescription></Alert>}
      <DialogFooter>
        <DialogClose asChild><Button type="button" variant="outline" disabled={busy}>Cancel</Button></DialogClose>
        <Button type="submit" disabled={busy}>{busy ? "Saving Component" : "Save Component"}</Button>
      </DialogFooter>
    </form>
  );
}
