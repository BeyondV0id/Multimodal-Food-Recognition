"use client";

import { cn } from "@/lib/utils";
import type { ComponentProps } from "react";

export type MessageProps = ComponentProps<"div"> & {
  from: "user" | "assistant";
};

export const Message = ({ from, className, ...props }: MessageProps) => (
  <div
    data-from={from}
    className={cn(
      "flex w-full",
      from === "user" ? "justify-end" : "justify-start",
      className
    )}
    {...props}
  />
);

export type MessageContentProps = ComponentProps<"div">;

export const MessageContent = ({ className, ...props }: MessageContentProps) => (
  <div
    data-slot="message-content"
    className={cn("flex flex-col gap-3 text-[15px] leading-relaxed", className)}
    {...props}
  />
);
