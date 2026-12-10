import { useState } from "react";
import { CircleHelp } from "lucide-react";
import { Question, QuestionDescription, QuestionInput, QuestionOption, QuestionOptions, QuestionPrompt, type QuestionValue } from "@/components/ai-elements/question";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { errorMessage, mealApi, type AnalysisReport, type ClarificationAnswer, type ClarificationQuestion } from "@/lib/api";

const emptyDraft: QuestionValue = { selectedValues: [], text: "" };

export function ClarificationForm({ report, onUpdate }: {
  report: AnalysisReport;
  onUpdate: (report: AnalysisReport) => void;
}) {
  const [drafts, setDrafts] = useState<Record<string, QuestionValue>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const answers: ClarificationAnswer[] = report.questions.flatMap((question) => {
    const draft = drafts[question.id] ?? emptyDraft;
    const value = draft.text.trim() || draft.selectedValues[0];
    return value ? [{ question_id: question.id, value }] : [];
  });

  async function send(skip: boolean) {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      const updated = await mealApi.clarify(report.analysis_id, answers, skip);
      setDrafts({});
      onUpdate(updated);
    } catch (failure) {
      setError(errorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div aria-busy={busy} className="flex flex-col gap-6 border-t border-border pt-5">
      <div>
        <p className="flex items-center gap-2 font-medium"><CircleHelp size={18} aria-hidden="true" /> Confirm what's on the plate</p>
        <QuestionDescription>Answer any questions you can to refine the report.</QuestionDescription>
      </div>

      {report.questions.map((question) => (
        <ClarificationQuestion
          key={question.id}
          question={question}
          value={drafts[question.id] ?? emptyDraft}
          disabled={busy}
          onValueChange={(value) => setDrafts((previous) => ({ ...previous, [question.id]: value }))}
        />
      ))}

      {error && <Alert variant="destructive"><AlertDescription>{error}</AlertDescription></Alert>}
      <div className="flex flex-wrap items-center gap-2">
        <Button type="button" disabled={busy || answers.length === 0} onClick={() => void send(false)}>
          {busy ? "Updating Report" : "Update Report"}
        </Button>
        <Button type="button" variant="ghost" disabled={busy} onClick={() => void send(true)}>
          {answers.length ? "Apply Answers and Skip Rest" : "Skip Questions"}
        </Button>
      </div>
    </div>
  );
}

function ClarificationQuestion({ question, value, disabled, onValueChange }: {
  question: ClarificationQuestion;
  value: QuestionValue;
  disabled: boolean;
  onValueChange: (value: QuestionValue) => void;
}) {
  return (
    <Question value={value} onValueChange={onValueChange} disabled={disabled} selectionMode="single">
      <QuestionPrompt>{question.prompt}</QuestionPrompt>
      {question.options.length > 0 && (
        <QuestionOptions aria-label="Answer options">
          {question.options.map((option) => (
            <QuestionOption key={option.value} value={option.value}>
              {option.label}
            </QuestionOption>
          ))}
        </QuestionOptions>
      )}
      {question.allow_free_text && (
        <QuestionInput
          aria-label={question.prompt}
          placeholder={question.options.length ? "Or enter another answer" : "Your answer"}
          maxLength={200}
        />
      )}
    </Question>
  );
}
