"use client";

import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";
import type { ComponentProps, FormEvent } from "react";
import { createContext, useCallback, useContext, useMemo, useState } from "react";

// ============================================================================
// Types
// ============================================================================

export type QuestionValue = {
  selectedValues: readonly string[];
  text: string;
};

export type QuestionResponse = {
  selectedValues: readonly string[];
  text?: string;
};

type QuestionContextValue = {
  value: QuestionValue;
  selectionMode: "single" | "multiple";
  disabled: boolean;
  select: (optionValue: string) => void;
  setText: (text: string) => void;
};

const QuestionContext = createContext<QuestionContextValue | null>(null);

const useQuestionContext = () => {
  const context = useContext(QuestionContext);
  if (!context) throw new Error("Question components must be used within <Question>");
  return context;
};

// ============================================================================
// Question
// ============================================================================

export type QuestionProps = Omit<ComponentProps<"form">, "onSubmit" | "defaultValue"> & {
  value?: QuestionValue;
  defaultValue?: QuestionValue;
  selectionMode?: "single" | "multiple";
  disabled?: boolean;
  onValueChange?: (value: QuestionValue) => void;
  onSubmit?: (response: QuestionResponse, event: FormEvent<HTMLFormElement>) => void | Promise<void>;
};

export const Question = ({
  value,
  defaultValue,
  selectionMode = "single",
  disabled = false,
  onValueChange,
  onSubmit,
  onReset,
  children,
  ...props
}: QuestionProps) => {
  const [internal, setInternal] = useState<QuestionValue>(defaultValue ?? { selectedValues: [], text: "" });
  const draft = value ?? internal;

  const update = useCallback(
    (next: QuestionValue) => {
      if (value === undefined) setInternal(next);
      onValueChange?.(next);
    },
    [onValueChange, value]
  );

  const select = useCallback(
    (optionValue: string) => {
      if (selectionMode === "multiple") {
        const selected = draft.selectedValues.includes(optionValue)
          ? draft.selectedValues.filter((item) => item !== optionValue)
          : [...draft.selectedValues, optionValue];
        update({ ...draft, selectedValues: selected });
      } else {
        update({ ...draft, selectedValues: [optionValue] });
      }
    },
    [draft, selectionMode, update]
  );

  const setText = useCallback((text: string) => update({ ...draft, text }), [draft, update]);

  const contextValue = useMemo<QuestionContextValue>(
    () => ({ value: draft, selectionMode, disabled, select, setText }),
    [draft, disabled, select, selectionMode, setText]
  );

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const text = draft.text.trim();
    void onSubmit?.({ selectedValues: draft.selectedValues, ...(text ? { text } : {}) }, event);
  };

  return (
    <QuestionContext.Provider value={contextValue}>
      <form
        data-slot="question"
        className={cn("flex w-full flex-col gap-3", props.className)}
        onSubmit={handleSubmit}
        onReset={onReset}
        {...props}
      >
        {children}
      </form>
    </QuestionContext.Provider>
  );
};

// ============================================================================
// Parts
// ============================================================================

export type QuestionPromptProps = ComponentProps<"p">;

export const QuestionPrompt = ({ className, ...props }: QuestionPromptProps) => (
  <p data-slot="question-prompt" className={cn("text-sm font-medium text-foreground", className)} {...props} />
);

export type QuestionDescriptionProps = ComponentProps<"p">;

export const QuestionDescription = ({ className, ...props }: QuestionDescriptionProps) => (
  <p data-slot="question-description" className={cn("text-sm text-muted-foreground", className)} {...props} />
);

export type QuestionOptionsProps = ComponentProps<"div">;

export const QuestionOptions = ({ className, ...props }: QuestionOptionsProps) => {
  const { selectionMode } = useQuestionContext();
  return (
    <div
      data-slot="question-options"
      role={selectionMode === "multiple" ? "group" : "radiogroup"}
      className={cn("flex flex-wrap gap-2", className)}
      {...props}
    />
  );
};

export type QuestionOptionProps = Omit<ComponentProps<typeof Button>, "value"> & {
  value: string;
};

export const QuestionOption = ({ value: optionValue, className, onClick, disabled, children, ...props }: QuestionOptionProps) => {
  const { value, select, disabled: questionDisabled } = useQuestionContext();
  const selected = value.selectedValues.includes(optionValue);
  return (
    <Button
      data-slot="question-option"
      type="button"
      role="radio"
      aria-checked={selected}
      aria-pressed={selected}
      variant={selected ? "default" : "outline"}
      size="sm"
      disabled={disabled ?? questionDisabled}
      onClick={(event) => {
        onClick?.(event);
        if (!event.defaultPrevented) select(optionValue);
      }}
      className={cn("rounded-full px-4", className)}
      value={optionValue}
      {...props}
    >
      {children}
    </Button>
  );
};

export type QuestionInputProps = ComponentProps<typeof Textarea>;

export const QuestionInput = ({ className, onChange, disabled, ...props }: QuestionInputProps) => {
  const { value, setText, disabled: questionDisabled } = useQuestionContext();
  return (
    <Textarea
      data-slot="question-input"
      value={value.text}
      disabled={disabled ?? questionDisabled}
      onChange={(event) => {
        onChange?.(event);
        if (!event.defaultPrevented) setText(event.currentTarget.value);
      }}
      className={cn("bg-background", className)}
      {...props}
    />
  );
};

export type QuestionActionsProps = ComponentProps<"div">;

export const QuestionActions = ({ className, ...props }: QuestionActionsProps) => (
  <div data-slot="question-actions" className={cn("flex flex-wrap items-center gap-2", className)} {...props} />
);

export type QuestionSubmitProps = ComponentProps<typeof Button>;

export const QuestionSubmit = ({ className, disabled, children, ...props }: QuestionSubmitProps) => {
  const { value, disabled: questionDisabled } = useQuestionContext();
  const empty = value.selectedValues.length === 0 && value.text.trim() === "";
  return (
    <Button
      data-slot="question-submit"
      type="submit"
      disabled={disabled ?? (questionDisabled || empty)}
      className={className}
      {...props}
    >
      {children ?? "Answer"}
    </Button>
  );
};
