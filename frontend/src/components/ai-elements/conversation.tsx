"use client";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { ArrowDownIcon } from "lucide-react";
import type { ComponentProps, ReactNode } from "react";
import { useCallback, useEffect, useRef, useState } from "react";

export type ConversationProps = ComponentProps<"div"> & {
  children: ReactNode;
};

export const Conversation = ({ className, children, onScroll, ...props }: ConversationProps) => {
  const scrollRef = useRef<HTMLDivElement>(null);
  const stickRef = useRef(true);
  const [showButton, setShowButton] = useState(false);

  const scrollToBottom = useCallback((behavior: ScrollBehavior = "auto") => {
    const el = scrollRef.current;
    if (el) el.scrollTo({ top: el.scrollHeight, behavior });
  }, []);

  useEffect(() => {
    if (stickRef.current) scrollToBottom();
  });

  useEffect(() => {
    const content = scrollRef.current?.firstElementChild;
    if (!content) return;
    const observer = new ResizeObserver(() => {
      if (stickRef.current) scrollToBottom();
    });
    observer.observe(content);
    return () => observer.disconnect();
  }, [scrollToBottom]);

  const handleScroll = (event: React.UIEvent<HTMLDivElement>) => {
    const el = event.currentTarget;
    const distance = el.scrollHeight - el.scrollTop - el.clientHeight;
    stickRef.current = distance < 96;
    setShowButton(distance >= 96);
    onScroll?.(event);
  };

  return (
    <div className={cn("relative flex-1 overflow-hidden", className)}>
      <div
        ref={scrollRef}
        onScroll={handleScroll}
        className="flex h-full flex-col overflow-y-auto"
        {...props}
      >
        {children}
      </div>
      {showButton && (
        <Button
          type="button"
          variant="outline"
          size="icon-sm"
          aria-label="Scroll to bottom"
          onClick={() => scrollToBottom("smooth")}
          className="absolute right-4 bottom-4 rounded-full bg-background shadow-sm"
        >
          <ArrowDownIcon aria-hidden="true" />
        </Button>
      )}
    </div>
  );
};

export type ConversationContentProps = ComponentProps<"div">;

export const ConversationContent = ({ className, ...props }: ConversationContentProps) => (
  <div className={cn("mx-auto flex w-full max-w-3xl flex-col gap-6 px-4 py-8 sm:px-6", className)} {...props} />
);
