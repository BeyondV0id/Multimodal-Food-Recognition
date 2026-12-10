"use client";

import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { cn } from "@/lib/utils";
import { ChevronDownIcon } from "lucide-react";
import type { ComponentProps, ReactNode } from "react";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";

// ============================================================================
// Types
// ============================================================================

type ReasoningContextValue = {
  isStreaming: boolean;
  isOpen: boolean;
  setIsOpen: (open: boolean) => void;
  duration: number | undefined;
};

const ReasoningContext = createContext<ReasoningContextValue | null>(null);

export const useReasoning = () => {
  const context = useContext(ReasoningContext);
  if (!context) throw new Error("Reasoning components must be used within <Reasoning>");
  return context;
};

// ============================================================================
// Reasoning
// ============================================================================

export type ReasoningProps = Omit<
  ComponentProps<typeof Collapsible>,
  "open" | "defaultOpen" | "onOpenChange"
> & {
  isStreaming?: boolean;
  open?: boolean;
  defaultOpen?: boolean;
  onOpenChange?: (open: boolean) => void;
  duration?: number;
};

export const Reasoning = ({
  isStreaming = false,
  open,
  defaultOpen = true,
  onOpenChange,
  duration: durationProp,
  className,
  children,
  ...props
}: ReasoningProps) => {
  const [internalOpen, setInternalOpen] = useState(defaultOpen);
  const [internalDuration, setInternalDuration] = useState<number | undefined>(undefined);
  const startRef = useRef<number | null>(null);
  const wasStreamingRef = useRef(false);

  const isOpen = open ?? internalOpen;

  const setIsOpen = useCallback(
    (next: boolean) => {
      if (open === undefined) setInternalOpen(next);
      onOpenChange?.(next);
    },
    [onOpenChange, open]
  );

  useEffect(() => {
    if (isStreaming) {
      if (startRef.current == null) startRef.current = Date.now();
      if (!wasStreamingRef.current) setIsOpen(true);
    } else if (wasStreamingRef.current) {
      if (startRef.current != null) {
        setInternalDuration((Date.now() - startRef.current) / 1000);
        startRef.current = null;
      }
      setIsOpen(false);
    }
    wasStreamingRef.current = isStreaming;
  }, [isStreaming, setIsOpen]);

  const contextValue = useMemo<ReasoningContextValue>(
    () => ({ isStreaming, isOpen, setIsOpen, duration: durationProp ?? internalDuration }),
    [durationProp, internalDuration, isOpen, isStreaming, setIsOpen]
  );

  return (
    <ReasoningContext.Provider value={contextValue}>
      <Collapsible
        data-slot="reasoning"
        open={isOpen}
        onOpenChange={setIsOpen}
        className={cn("w-full", className)}
        {...props}
      >
        {children}
      </Collapsible>
    </ReasoningContext.Provider>
  );
};

// ============================================================================
// Parts
// ============================================================================

function formatDuration(duration: number): string {
  return duration < 10 ? duration.toFixed(1) : String(Math.round(duration));
}

export type ReasoningTriggerProps = ComponentProps<typeof CollapsibleTrigger> & {
  getThinkingMessage?: (isStreaming: boolean, duration?: number) => ReactNode;
};

export const ReasoningTrigger = ({ getThinkingMessage, className, children, ...props }: ReasoningTriggerProps) => {
  const { isStreaming, duration } = useReasoning();
  const message =
    children ??
    getThinkingMessage?.(isStreaming, duration) ??
    (isStreaming
      ? "Thinking..."
      : duration != null
        ? `Thought for ${formatDuration(duration)} seconds`
        : "Thought");

  return (
    <CollapsibleTrigger
      data-slot="reasoning-trigger"
      className={cn(
        "flex w-full items-center gap-2 py-1 text-left text-sm text-muted-foreground transition-colors hover:text-foreground",
        "data-[state=open]:text-foreground",
        className
      )}
      {...props}
    >
      <span className={cn("flex-1", isStreaming && "motion-safe:animate-pulse")}>{message}</span>
      <ChevronDownIcon
        className="size-4 shrink-0 transition-transform data-[state=open]:rotate-180"
        aria-hidden="true"
      />
    </CollapsibleTrigger>
  );
};

export type ReasoningContentProps = Omit<ComponentProps<typeof CollapsibleContent>, "children"> & {
  children: string;
};

export const ReasoningContent = ({ className, children, ...props }: ReasoningContentProps) => (
  <CollapsibleContent
    data-slot="reasoning-content"
    className={cn("ml-[7px] space-y-2 border-l border-border pt-2 pl-4", className)}
    {...props}
  >
    {children.split(/\n\n+/).filter(Boolean).map((paragraph, index) => (
      <p key={index} className="text-sm leading-relaxed text-muted-foreground">
        {paragraph}
      </p>
    ))}
  </CollapsibleContent>
);
