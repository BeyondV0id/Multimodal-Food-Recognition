import { useEffect, useState } from "react";
import type { FileUIPart } from "ai";
import { ImagePlusIcon } from "lucide-react";
import { Attachment, AttachmentPreview, AttachmentRemove, Attachments } from "@/components/ai-elements/attachments";
import { PromptInput, PromptInputBody, PromptInputButton, PromptInputFooter, PromptInputHeader, PromptInputSubmit, PromptInputTextarea, PromptInputTools, usePromptInputAttachments, type PromptInputMessage } from "@/components/ai-elements/prompt-input";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { cn } from "@/lib/utils";

const acceptedTypes = "image/jpeg,image/png,image/webp";

async function filePartToFile(part: FileUIPart): Promise<File> {
  const blob = await (await fetch(part.url)).blob();
  return new File([blob], part.filename ?? "meal-photo", { type: part.mediaType });
}

function AttachmentsDisplay() {
  const attachments = usePromptInputAttachments();
  if (attachments.files.length === 0) return null;
  return (
    <PromptInputHeader>
      <Attachments variant="inline">
        {attachments.files.map((attachment) => (
          <Attachment data={attachment} key={attachment.id} onRemove={() => attachments.remove(attachment.id)}>
            <AttachmentPreview />
            <AttachmentRemove label="Remove selected photo" />
          </Attachment>
        ))}
      </Attachments>
    </PromptInputHeader>
  );
}

function AttachButton({ busy }: { busy: boolean }) {
  const attachments = usePromptInputAttachments();
  return (
    <PromptInputButton
      type="button"
      aria-label="Attach meal photo"
      title="Attach meal photo"
      disabled={busy}
      onClick={() => attachments.openFileDialog()}
    >
      <ImagePlusIcon aria-hidden="true" />
    </PromptInputButton>
  );
}

function ComposerFields({ busy, ready, draft, maxMessageLength, maxContextLength, onChange }: {
  busy: boolean;
  ready: boolean;
  draft: string;
  maxMessageLength: number;
  maxContextLength: number;
  onChange: (draft: string) => void;
}) {
  const attachments = usePromptInputAttachments();
  const hasPhoto = attachments.files.length > 0;
  const limit = hasPhoto ? maxContextLength : maxMessageLength;
  return (
    <>
      <AttachmentsDisplay />
      <PromptInputBody>
        <PromptInputTextarea
          aria-label="Chat message"
          value={draft}
          onChange={(event) => onChange(event.currentTarget.value)}
          placeholder={hasPhoto ? "Add a note about the meal" : "Message or attach a meal photo"}
          maxLength={limit}
          readOnly={busy}
        />
      </PromptInputBody>
      {draft.length > limit && <p className="px-4 text-xs text-destructive">Use up to {limit} characters.</p>}
      <PromptInputFooter>
        <PromptInputTools>
          <AttachButton busy={busy} />
        </PromptInputTools>
        <PromptInputSubmit
          aria-label={hasPhoto ? "Analyze photo" : "Send message"}
          status={busy ? "submitted" : "ready"}
          disabled={!ready || busy || (!hasPhoto && !draft.trim()) || draft.length > limit}
        />
      </PromptInputFooter>
    </>
  );
}

export function ChatComposer({ active, busy, ready, maxUploadMb, maxMessageLength, maxContextLength, onSend, seed }: {
  active: boolean;
  busy: boolean;
  ready: boolean;
  maxUploadMb: number;
  maxMessageLength: number;
  maxContextLength: number;
  onSend: (text: string, photo?: { file: File; preview: FileUIPart }) => Promise<boolean>;
  seed: { text: string } | null;
}) {
  const [draft, setDraft] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);

  useEffect(() => {
    if (seed) setDraft(seed.text);
  }, [seed]);

  async function handleSubmit(message: PromptInputMessage) {
    const part = message.files?.[0];
    const text = message.text.trim();
    const limit = part ? maxContextLength : maxMessageLength;
    if ((!part && !text) || !ready || busy) return false;
    if (text.length > limit) {
      setError(`Use up to ${limit} characters for this message.`);
      return false;
    }
    setError(null);
    try {
      const sent = await onSend(text, part ? { file: await filePartToFile(part), preview: part } : undefined);
      if (sent) setDraft("");
      return sent;
    } catch {
      setError("Could not read the attached photo. Remove it and attach it again.");
      return false;
    }
  }

  return (
    <div className="flex flex-col gap-2">
      <div
        onDragOver={(event) => { event.preventDefault(); if (!busy) setDragging(true); }}
        onDragLeave={() => setDragging(false)}
        onDrop={(event) => { event.preventDefault(); setDragging(false); }}
        className={cn(dragging && "rounded-2xl ring-2 ring-ring ring-offset-2 ring-offset-background")}
      >
        <PromptInput
          onSubmit={handleSubmit}
          accept={acceptedTypes}
          multiple={false}
          globalDrop={active && !busy}
          maxFileSize={maxUploadMb * 1024 * 1024}
          onError={({ message }) => setError(message)}
          aria-busy={busy}
        >
          <ComposerFields
            busy={busy}
            ready={ready}
            draft={draft}
            maxMessageLength={maxMessageLength}
            maxContextLength={maxContextLength}
            onChange={setDraft}
          />
        </PromptInput>
      </div>
      {error && <Alert variant="destructive"><AlertDescription>{error}</AlertDescription></Alert>}
    </div>
  );
}
