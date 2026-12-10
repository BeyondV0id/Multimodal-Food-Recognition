"use client";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import type { ChatStatus, FileUIPart } from "ai";
import { ArrowUpIcon, LoaderCircleIcon } from "lucide-react";
import type { ComponentProps, FormEvent } from "react";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";

// ============================================================================
// Types
// ============================================================================

export type PromptInputMessage = {
  text: string;
  files?: FileUIPart[];
};

export type PromptInputError = {
  code: "max_files" | "max_file_size" | "accept";
  message: string;
};

type AttachmentsContextValue = {
  files: (FileUIPart & { id: string })[];
  add: (files: FileList | File[]) => void;
  remove: (id: string) => void;
  clear: () => void;
  openFileDialog: () => void;
};

const AttachmentsContext = createContext<AttachmentsContextValue | null>(null);

export const usePromptInputAttachments = () => {
  const context = useContext(AttachmentsContext);
  if (!context) {
    throw new Error("usePromptInputAttachments must be used within <PromptInput>");
  }
  return context;
};

// ============================================================================
// Validation helpers
// ============================================================================

const typeByExtension: Record<string, string> = {
  jpeg: "image/jpeg",
  jpg: "image/jpeg",
  png: "image/png",
  webp: "image/webp",
};

function effectiveType(file: File): string {
  if (file.type) return file.type;
  const extension = file.name.split(".").at(-1)?.toLowerCase() ?? "";
  return typeByExtension[extension] ?? "";
}

function matchesAccept(file: File, accept?: string): boolean {
  if (!accept) return true;
  const type = effectiveType(file);
  return accept.split(",").some((raw) => {
    const token = raw.trim().toLowerCase();
    if (!token) return false;
    if (token.startsWith(".")) return file.name.toLowerCase().endsWith(token);
    if (token.endsWith("/*")) return type.startsWith(token.slice(0, -1));
    return type === token;
  });
}

// ============================================================================
// PromptInput
// ============================================================================

export type PromptInputProps = Omit<ComponentProps<"form">, "onSubmit" | "onError"> & {
  onSubmit?: (message: PromptInputMessage, event: FormEvent<HTMLFormElement>) => void | boolean | Promise<void | boolean>;
  accept?: string;
  multiple?: boolean;
  globalDrop?: boolean;
  maxFiles?: number;
  maxFileSize?: number;
  onError?: (error: PromptInputError) => void;
};

export const PromptInput = ({
  className,
  onSubmit,
  accept,
  multiple = true,
  globalDrop = false,
  maxFiles,
  maxFileSize,
  onError,
  children,
  ...props
}: PromptInputProps) => {
  const [files, setFiles] = useState<(FileUIPart & { id: string })[]>([]);
  const inputRef = useRef<HTMLInputElement>(null);

  const add = useCallback(
    (incoming: FileList | File[]) => {
      const incomingFiles = [...incoming];
      if (incomingFiles.length === 0) return;
      const limit = multiple ? (maxFiles ?? Number.POSITIVE_INFINITY) : 1;
      const accepted: File[] = [];
      let count = files.length;
      for (const file of incomingFiles) {
        if (!matchesAccept(file, accept)) {
          onError?.({ code: "accept", message: `"${file.name}" is not an accepted file type.` });
          continue;
        }
        if (maxFileSize != null && file.size > maxFileSize) {
          onError?.({
            code: "max_file_size",
            message: `"${file.name}" is larger than the maximum allowed size.`,
          });
          continue;
        }
        if (count >= limit) {
          onError?.({
            code: "max_files",
            message: multiple ? `Up to ${limit} files can be attached.` : "Only one file can be attached.",
          });
          continue;
        }
        accepted.push(file);
        count += 1;
      }
      if (accepted.length === 0) return;
      void Promise.all(accepted.map(async (file) => {
        const url = await new Promise<string>((resolve, reject) => {
          const reader = new FileReader();
          reader.onload = () => resolve(String(reader.result));
          reader.onerror = () => reject(reader.error);
          reader.readAsDataURL(file);
        });
        return {
          part: { type: "file" as const, id: url, url, filename: file.name, mediaType: file.type },
        };
      })).then((converted) => {
        setFiles((previous) => [...previous, ...converted.map((entry) => entry.part)]);
      });
    },
    [accept, files.length, maxFileSize, maxFiles, multiple, onError]
  );

  const remove = useCallback((id: string) => {
    setFiles((previous) => previous.filter((item) => item.id !== id));
  }, []);

  const clear = useCallback(() => setFiles([]), []);

  const openFileDialog = useCallback(() => inputRef.current?.click(), []);

  useEffect(() => {
    if (!globalDrop) return;
    const onDragOver = (event: DragEvent) => event.preventDefault();
    const onDrop = (event: DragEvent) => {
      event.preventDefault();
      if (event.dataTransfer?.files.length) add(event.dataTransfer.files);
    };
    document.addEventListener("dragover", onDragOver);
    document.addEventListener("drop", onDrop);
    return () => {
      document.removeEventListener("dragover", onDragOver);
      document.removeEventListener("drop", onDrop);
    };
  }, [add, globalDrop]);

  const contextValue = useMemo<AttachmentsContextValue>(
    () => ({ files, add, remove, clear, openFileDialog }),
    [add, clear, files, openFileDialog, remove]
  );

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const text = String(new FormData(event.currentTarget).get("prompt-input-text") ?? "");
    if (await onSubmit?.({ text, files }, event) === true) clear();
  };

  return (
    <AttachmentsContext.Provider value={contextValue}>
      <form
        data-slot="prompt-input"
        className={cn(
          "w-full overflow-hidden rounded-2xl border border-input bg-card shadow-sm transition-shadow",
          "focus-within:border-ring focus-within:ring-[3px] focus-within:ring-ring/20",
          className
        )}
        onSubmit={handleSubmit}
        {...props}
      >
        <input
          ref={inputRef}
          type="file"
          accept={accept}
          multiple={multiple}
          className="hidden"
          onChange={(event) => {
            if (event.currentTarget.files) add(event.currentTarget.files);
            event.currentTarget.value = "";
          }}
        />
        {children}
      </form>
    </AttachmentsContext.Provider>
  );
};

// ============================================================================
// Parts
// ============================================================================

export type PromptInputBodyProps = ComponentProps<"div">;

export const PromptInputBody = ({ className, ...props }: PromptInputBodyProps) => (
  <div data-slot="prompt-input-body" className={className} {...props} />
);

export type PromptInputTextareaProps = ComponentProps<"textarea">;

export const PromptInputTextarea = ({ className, name = "prompt-input-text", onKeyDown, ...props }: PromptInputTextareaProps) => (
  <textarea
    data-slot="prompt-input-textarea"
    name={name}
    rows={1}
    className={cn(
      "max-h-40 w-full resize-none bg-transparent px-4 pt-3.5 pb-1 text-[15px] leading-relaxed outline-none",
      "placeholder:text-muted-foreground",
      className
    )}
    onKeyDown={(event) => {
      onKeyDown?.(event);
      if (event.defaultPrevented || event.nativeEvent.isComposing) return;
      if (event.key === "Enter" && !event.shiftKey) {
        event.preventDefault();
        event.currentTarget.form?.requestSubmit();
      }
    }}
    {...props}
  />
);

export type PromptInputHeaderProps = ComponentProps<"div">;

export const PromptInputHeader = ({ className, ...props }: PromptInputHeaderProps) => (
  <div data-slot="prompt-input-header" className={cn("px-3 pt-3", className)} {...props} />
);

export type PromptInputFooterProps = ComponentProps<"div">;

export const PromptInputFooter = ({ className, ...props }: PromptInputFooterProps) => (
  <div
    data-slot="prompt-input-footer"
    className={cn("flex items-center justify-between gap-2 px-2 pb-2", className)}
    {...props}
  />
);

export type PromptInputToolsProps = ComponentProps<"div">;

export const PromptInputTools = ({ className, ...props }: PromptInputToolsProps) => (
  <div data-slot="prompt-input-tools" className={cn("flex items-center gap-1", className)} {...props} />
);

export type PromptInputButtonProps = ComponentProps<typeof Button>;

export const PromptInputButton = ({ className, variant = "ghost", size = "icon-sm", ...props }: PromptInputButtonProps) => (
  <Button
    data-slot="prompt-input-button"
    variant={variant}
    size={size}
    className={cn("rounded-full text-muted-foreground hover:text-foreground", className)}
    {...props}
  />
);

export type PromptInputSubmitProps = Omit<ComponentProps<typeof Button>, "type"> & {
  status?: ChatStatus;
};

export const PromptInputSubmit = ({ status = "ready", className, children, disabled, ...props }: PromptInputSubmitProps) => {
  const busy = status === "submitted" || status === "streaming";
  return (
    <Button
      data-slot="prompt-input-submit"
      type="submit"
      size="icon"
      aria-label="Analyze photo"
      disabled={disabled || busy}
      className={cn("rounded-full bg-primary text-primary-foreground hover:bg-primary/90", className)}
      {...props}
    >
      {children ?? (busy ? <LoaderCircleIcon className="animate-spin" aria-hidden="true" /> : <ArrowUpIcon aria-hidden="true" />)}
    </Button>
  );
};
