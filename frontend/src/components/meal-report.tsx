import { useState } from "react";
import { BookOpen, ChevronDown, CircleHelp, Trash2 } from "lucide-react";
import { Reasoning, ReasoningContent, ReasoningTrigger } from "@/components/ai-elements/reasoning";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle, AlertDialogTrigger } from "@/components/ui/alert-dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { ClarificationForm } from "@/components/clarification-form";
import { ComponentEditor } from "@/components/component-editor";
import { errorMessage, mealApi, type AnalysisReport, type MealComponent } from "@/lib/api";
import { formatAmount, formatConfidence, formatCoverage, formatSource, formatTerm, formatWhole, sourceUrl } from "@/lib/display";

const macroFields = [
  { key: "protein_g", label: "Protein" },
  { key: "carb_g", label: "Carbohydrates" },
  { key: "fat_g", label: "Fat" },
] satisfies { key: keyof AnalysisReport["meal"]["totals"]; label: string }[];

function MacroAmounts({ nutrients }: { nutrients: AnalysisReport["meal"]["totals"] }) {
  return (
    <dl className="macro-grid">
      {macroFields.map(({ key, label }) => (
        <div key={key}>
          <dt>{label}</dt>
          <dd>{nutrients[key] == null ? <span className="not-reported">Not reported</span> : <>{formatAmount(nutrients[key])} <small>g</small></>}</dd>
        </div>
      ))}
    </dl>
  );
}

function FoodSource({ source, reference }: { source: string; reference: string }) {
  const url = sourceUrl(source, reference);
  const title = `${formatSource(source)} · ${reference}`;
  return url ? <a href={url} target="_blank" rel="noreferrer" className="source-link">{title}</a> : <span>{title}</span>;
}

function ComponentRow({ component, reportId, onUpdate }: {
  component: MealComponent; reportId: string; onUpdate: (result: AnalysisReport) => void;
}) {
  const { confidence_band: band, mass_g: mass, mass_range: range, nutrients, food } = component;
  return (
    <Collapsible className="component-row">
      <div className="component-line">
        <CollapsibleTrigger asChild>
          <Button variant="ghost" className="component-toggle" aria-label={`Details for ${component.display_label}`}>
            <ChevronDown className="component-chevron" aria-hidden="true" />
            <span className="component-name">{component.display_label}<small>{food ? `${formatSource(food.source)} · ${formatTerm(food.physical_state)}` : "No database match"}</small></span>
            <Badge className={`confidence confidence-${band}`} variant="outline">{band} confidence</Badge>
            <span className="component-stat">{mass == null ? "Not reported" : `${formatAmount(mass)} g`}</span>
            <span className="component-stat">{nutrients.kcal == null ? "Not reported" : `${formatAmount(nutrients.kcal)} kcal`}</span>
          </Button>
        </CollapsibleTrigger>
        <ComponentEditor analysisId={reportId} component={component} onUpdate={onUpdate} />
      </div>
      <CollapsibleContent className="component-details">
        <MacroAmounts nutrients={nutrients} />
        <dl className="component-facts">
          {range && <div><dt>Portion range</dt><dd>{formatAmount(range.low)} to {formatAmount(range.high)} g</dd></div>}
          {component.portion && <div><dt>Portion method</dt><dd>{formatTerm(component.portion.method)}</dd></div>}
          {food && <div><dt>Database record</dt><dd><FoodSource source={food.source} reference={food.source_ref} /></dd></div>}
        </dl>
        {component.flags.length > 0 && <p className="text-sm text-muted-foreground">{component.flags.map(formatTerm).join(" · ")}</p>}
      </CollapsibleContent>
    </Collapsible>
  );
}

function DeleteReport({ id, onDelete }: { id: string; onDelete: () => void }) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function remove() {
    setBusy(true);
    setError(null);
    try {
      await mealApi.delete(id);
      setOpen(false);
      onDelete();
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  return (
    <AlertDialog open={open} onOpenChange={(next) => { if (!busy) { setOpen(next); setError(null); } }}>
      <AlertDialogTrigger asChild>
        <Button variant="ghost" size="sm" className="text-muted-foreground"><Trash2 /> Delete Report</Button>
      </AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Delete this report?</AlertDialogTitle>
          <AlertDialogDescription>This deletes the saved report and its uploaded photo.</AlertDialogDescription>
        </AlertDialogHeader>
        {error && <Alert variant="destructive"><AlertDescription>{error}</AlertDescription></Alert>}
        <AlertDialogFooter>
          <AlertDialogCancel disabled={busy}>Cancel</AlertDialogCancel>
          <AlertDialogAction variant="destructive" disabled={busy} onClick={(event) => { event.preventDefault(); void remove(); }}>
            {busy ? "Deleting Report" : "Delete Report"}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}

export function MealReport({ report, onUpdate, onDelete }: {
  report: AnalysisReport; onUpdate: (result: AnalysisReport) => void; onDelete: () => void;
}) {
  const { meal, components, provenance, limitations } = report;
  const rangeKnown = meal.kcal_p10 != null && meal.kcal_p90 != null;
  const byMass = [...components].sort((a, b) => (b.mass_g ?? -1) - (a.mass_g ?? -1));
  const names = new Map(components.map((part) => [part.ord, part.display_label]));
  const sourcesUsed = [...new Set(provenance.map((row) => row.source))].map(formatSource);
  const usesVisionEstimates = provenance.some((row) => row.source === "VLM_DIRECT");
  return (
    <div className="flex w-full flex-col gap-6">
      <div>
        <p className="text-2xl font-semibold tracking-tight">
          {meal.kcal_p50 == null ? "Energy not reported" : <>{formatWhole(meal.kcal_p50)} <span className="text-base font-normal text-muted-foreground">kcal estimated</span></>}
        </p>
        {rangeKnown && (
          <p className="mt-1 text-sm text-muted-foreground">
            Likely range {formatAmount(meal.kcal_p10)} to {formatAmount(meal.kcal_p90)} kcal
          </p>
        )}
        <p className="mt-1 text-sm text-muted-foreground">
          {meal.n_matched} of {meal.n_components} components matched to a database record
          {" · "}{formatCoverage(meal.matched_mass_pct)} of the matched mass
          {" · "}Confidence {formatConfidence(meal.confidence)}
        </p>
        {report.image.quality_flags.length > 0 && (
          <p className="mt-2 text-sm text-muted-foreground">Photo quality: {report.image.quality_flags.map(formatTerm).join(", ")}</p>
        )}
      </div>

      <Reasoning defaultOpen={false} duration={report.latency_ms != null ? report.latency_ms / 1000 : undefined}>
        <ReasoningTrigger getThinkingMessage={() => "How this was calculated"} />
        <ReasoningContent>
          {[
            `Identified ${meal.n_components} food ${meal.n_components === 1 ? "component" : "components"} on the plate.`,
            `Matched ${meal.n_matched} to nutrition database records.`,
            ...(usesVisionEstimates
              ? ["The vision model estimated portions and nutrients for this report."]
              : provenance.length > 0 ? ["Calculated totals from per-100 g database values."] : []),
            ...(sourcesUsed.length > 0 ? [`Sources: ${sourcesUsed.join(", ")}.`] : []),
          ].join("\n\n")}
        </ReasoningContent>
      </Reasoning>

      <div>
        <MacroAmounts nutrients={meal.totals} />
        {meal.macro_split && (
          <figure className="macro-split">
            <figcaption><strong>Macro split</strong></figcaption>
            <ul>
              <li><span style={{ background: "var(--macro-protein)" }} aria-hidden="true" />Protein <strong>{formatAmount(meal.macro_split.protein_pct)}%</strong></li>
              <li><span style={{ background: "var(--macro-carb)" }} aria-hidden="true" />Carb <strong>{formatAmount(meal.macro_split.carb_pct)}%</strong></li>
              <li><span style={{ background: "var(--macro-fat)" }} aria-hidden="true" />Fat <strong>{formatAmount(meal.macro_split.fat_pct)}%</strong></li>
            </ul>
          </figure>
        )}
      </div>

      {report.status === "needs_clarification" && report.questions.length > 0 && (
        <ClarificationForm report={report} onUpdate={onUpdate} />
      )}

      <div>
        <div className="mb-1 flex items-center justify-between">
          <h2 className="text-sm font-medium">Components</h2>
          <ComponentEditor analysisId={report.analysis_id} onUpdate={onUpdate} />
        </div>
        {byMass.length > 0 ? byMass.map((part) => (
          <ComponentRow key={part.ord} component={part} reportId={report.analysis_id} onUpdate={onUpdate} />
        )) : <p className="text-sm text-muted-foreground">No food components were identified. You can add a component or try a clearer photo.</p>}
      </div>

      <div className="flex flex-col gap-4">
        <h2 className="text-sm font-medium">Sources and uncertainties</h2>
        {limitations.length > 0 && (
          <ul className="limitation-list">
            {limitations.map((note) => <li key={note}><CircleHelp size={15} aria-hidden="true" /><span>{note}</span></li>)}
          </ul>
        )}
        {provenance.length > 0 && (
          <Collapsible>
            <CollapsibleTrigger asChild>
              <Button variant="outline" size="sm" className="w-fit"><BookOpen /> View Nutrient Records <ChevronDown aria-hidden="true" /></Button>
            </CollapsibleTrigger>
            <CollapsibleContent className="pt-3">
              <ul className="provenance-list">
                {provenance.map((row, index) => (
                  <li key={`${row.component_ord}-${row.nutrient}-${index}`}>
                    <strong>{names.get(row.component_ord) ?? "Food component"}</strong>
                    <span>{formatTerm(row.nutrient)} · <FoodSource source={row.source} reference={row.source_ref} /></span>
                    {row.note && <small>{row.note}</small>}
                  </li>
                ))}
              </ul>
            </CollapsibleContent>
          </Collapsible>
        )}
        <p className="text-sm text-muted-foreground">{report.disclaimer}</p>
        <div className="report-footer"><span>{report.model} · Database {report.kb_version}</span><DeleteReport id={report.analysis_id} onDelete={onDelete} /></div>
      </div>
    </div>
  );
}
