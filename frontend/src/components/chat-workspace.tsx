import { useEffect, useRef, useState } from "react";
import type { FileUIPart } from "ai";
import { CircleAlert } from "lucide-react";
import { Attachment, AttachmentPreview, Attachments } from "@/components/ai-elements/attachments";
import { Conversation, ConversationContent } from "@/components/ai-elements/conversation";
import { Message, MessageContent } from "@/components/ai-elements/message";
import { Reasoning, ReasoningContent, ReasoningTrigger } from "@/components/ai-elements/reasoning";
import { Suggestion } from "@/components/ai-elements/suggestion";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { SidebarProvider } from "@/components/ui/sidebar";
import { ChatSidebar, ChatSidebarToggle } from "@/components/chat-sidebar";
import { MealReport } from "@/components/meal-report";
import { ChatComposer } from "@/components/photo-form";
import { TypingReply } from "@/components/typing-reply";
import { errorMessage, mealApi, type AnalysisReport, type ProviderMetadata } from "@/lib/api";
import {
  createThread, latestReport, loadWorkspace, reportLocation, threadTitle, updateThread,
  type ChatAction, type ChatTurn,
} from "@/lib/chat-threads";

type WorkKind = "photo" | "meal" | "text";
type Pending = { kind: "pending"; id: string; question: string; work: WorkKind };
type ReportState = { kind: "ready"; report: AnalysisReport } | { kind: "error"; message: string };
type Photo = { file: File; preview: FileUIPart };

const processCopy: Record<WorkKind, { title: string; waiting: string; done: string }> = {
  photo: {
    title: "Analyzing the photo",
    waiting: "Checking the attached photo and preparing a meal report.",
    done: "The photo analysis returned a saved report with its estimates and sources.",
  },
  meal: {
    title: "Checking the meal report",
    waiting: "Finding the food or nutrient you asked about in the saved report.",
    done: "Used your question, the previous topic, and the saved meal report.",
  },
  text: {
    title: "Preparing a reply",
    waiting: "Reading your message and recent messages in this chat.",
    done: "Used the messages in this chat for context.",
  },
};

const suggestions = ["What can you tell from a meal photo?", "How reliable are the estimates?"];

function TurnProgress({ work, waiting }: { work: WorkKind; waiting: boolean }) {
  const copy = processCopy[work];
  return (
    <Reasoning defaultOpen={false} isStreaming={waiting} className="motion-reduce:animate-none">
      <ReasoningTrigger getThinkingMessage={() => waiting ? copy.title : "How this was answered"} />
      <ReasoningContent>{waiting ? copy.waiting : copy.done}</ReasoningContent>
    </Reasoning>
  );
}

export function ChatWorkspace({ storageKey, active, metadata, unavailable, retry }: {
  storageKey: string;
  active: boolean;
  metadata: ProviderMetadata | null;
  unavailable?: string;
  retry: () => void;
}) {
  const [workspace, setWorkspace] = useState(() => loadWorkspace(storageKey));
  const [reports, setReports] = useState<Record<string, ReportState>>({});
  const [pendingByThread, setPendingByThread] = useState<Record<string, Pending | undefined>>({});
  const [errors, setErrors] = useState<Record<string, string | undefined>>({});
  const [preview, setPreview] = useState<{ turnId: string; image: FileUIPart } | null>(null);
  const [revealing, setRevealing] = useState<string | null>(null);
  const [seed, setSeed] = useState<{ text: string } | null>(null);
  const [storageUnavailable, setStorageUnavailable] = useState(false);
  const inFlight = useRef(new Set<string>());

  const thread = workspace.threads.find((chat) => chat.id === workspace.activeId) ?? workspace.threads[0];
  const latest = latestReport(thread);
  const analysisId = latest?.analysisId;
  const reportState = analysisId ? reports[analysisId] : undefined;
  const pending = pendingByThread[thread.id];
  const failure = errors[thread.id];

  useEffect(() => {
    try {
      window.localStorage.setItem(storageKey, JSON.stringify(workspace));
    } catch {
      setStorageUnavailable(true);
    }
  }, [storageKey, workspace]);

  useEffect(() => {
    if (active) window.history.replaceState(window.history.state, "", reportLocation(analysisId));
  }, [active, analysisId]);

  useEffect(() => {
    if (!metadata || !analysisId || reportState) return;
    const controller = new AbortController();
    void mealApi.get(analysisId, controller.signal).then(
      (report) => {
        if (!controller.signal.aborted) {
          setReports((current) => ({ ...current, [analysisId]: { kind: "ready", report } }));
        }
      },
      (error: unknown) => {
        if (!controller.signal.aborted) {
          setReports((current) => ({ ...current, [analysisId]: { kind: "error", message: errorMessage(error) } }));
        }
      },
    );
    return () => controller.abort();
  }, [analysisId, metadata, reportState]);

  function chooseThread(id: string) {
    setSeed(null);
    setWorkspace((current) => ({ ...current, activeId: id }));
  }

  function newChat() {
    const empty = workspace.threads.find((chat) =>
      !chat.archived && !chat.pinned && !chat.title && !chat.turns.length && !inFlight.current.has(chat.id)
    );
    if (empty) {
      chooseThread(empty.id);
      return;
    }
    const created = createThread();
    setSeed(null);
    setWorkspace((current) => ({ ...current, activeId: created.id, threads: [created, ...current.threads] }));
  }

  function changeChat(id: string, action: ChatAction) {
    const removeFromList = action.kind === "delete" || (action.kind === "archive" && action.archived);
    const replacement = removeFromList ? createThread() : null;
    if (replacement && id === workspace.activeId) setSeed(null);
    if (action.kind === "delete") {
      inFlight.current.delete(id);
      const deleted = workspace.threads.find((chat) => chat.id === id);
      setPreview((current) => current && (
        current.turnId === pendingByThread[id]?.id || deleted?.turns.some((turn) => turn.id === current.turnId)
      ) ? null : current);
      setPendingByThread((current) => ({ ...current, [id]: undefined }));
      setErrors((current) => ({ ...current, [id]: undefined }));
    }
    setWorkspace((current) => {
      const threads = action.kind === "delete"
        ? current.threads.filter((chat) => chat.id !== id)
        : current.threads.map((chat) => chat.id === id ? updateThread(chat, action) : chat);
      if (!replacement || current.activeId !== id) return { ...current, threads };
      const visible = threads.filter((chat) => !chat.archived);
      const next = visible.find((chat) => chat.pinned) ?? visible[0];
      if (next) return { ...current, activeId: next.id, threads };
      return { ...current, activeId: replacement.id, threads: [replacement, ...threads] };
    });
  }

  function saveReport(report: AnalysisReport) {
    setReports((current) => ({ ...current, [report.analysis_id]: { kind: "ready", report } }));
  }

  function removeReport(id: string) {
    setWorkspace((current) => ({
      ...current,
      threads: current.threads.map((chat) => ({
        ...chat, turns: chat.turns.filter((entry) => entry.analysisId !== id),
      })),
    }));
    setReports((current) => {
      const next = { ...current };
      delete next[id];
      return next;
    });
  }

  async function send(text: string, photo?: Photo): Promise<boolean> {
    const threadId = thread.id;
    if (!metadata || inFlight.current.has(threadId)) return false;
    const id = crypto.randomUUID();
    const question = text || "Analyze this meal photo";
    const work = photo ? "photo" : analysisId ? "meal" : "text";
    inFlight.current.add(threadId);
    if (photo) setPreview({ turnId: id, image: photo.preview });
    setErrors((current) => ({ ...current, [threadId]: undefined }));
    setPendingByThread((current) => ({ ...current, [threadId]: { kind: "pending", id, question, work } }));

    try {
      let completed: ChatTurn;
      let uploadedReport: AnalysisReport | undefined;
      if (photo) {
        const report = await mealApi.analyze(photo.file, text);
        uploadedReport = report;
        completed = {
          kind: "report", id, question, analysisId: report.analysis_id,
          answer: "The meal report is ready. You can ask about the foods, portions, or nutrition estimates below.",
        };
      } else if (analysisId) {
        const previous = [...thread.turns].reverse().find((entry) => entry.kind === "reply" && entry.analysisId === analysisId);
        const reply = await mealApi.ask(analysisId, text, previous?.kind === "reply" ? previous.focus : undefined);
        completed = { kind: "reply", id, question, analysisId, ...reply };
      } else {
        const history = thread.turns.filter((entry) => entry.kind === "reply" && !entry.analysisId)
          .slice(-metadata.max_chat_history).map(({ question, answer }) => ({ question, answer }));
        const reply = await mealApi.chat(text, history);
        completed = { kind: "reply", id, question, answer: reply.answer };
      }
      if (!inFlight.current.has(threadId)) return false;
      if (uploadedReport) saveReport(uploadedReport);
      setRevealing(id);
      setWorkspace((current) => ({
        ...current,
        threads: current.threads.map((chat) => chat.id === threadId
          ? { ...chat, turns: [...chat.turns, completed] } : chat),
      }));
      return true;
    } catch (error) {
      if (inFlight.current.has(threadId)) {
        setErrors((current) => ({ ...current, [threadId]: errorMessage(error) }));
      }
      return false;
    } finally {
      inFlight.current.delete(threadId);
      setPendingByThread((current) => ({ ...current, [threadId]: undefined }));
    }
  }

  const turns = pending ? [...thread.turns, pending] : thread.turns;

  return (
    <main id={active ? "main" : undefined} className={active ? "flex min-h-0 flex-1 overflow-hidden" : "hidden"}>
      <SidebarProvider
        className="relative min-h-0"
        open={workspace.sidebarOpen}
        onOpenChange={(sidebarOpen) => setWorkspace((current) => ({ ...current, sidebarOpen }))}
      >
        <ChatSidebar
          chats={workspace.threads}
          activeId={thread.id}
          onChoose={chooseThread}
          onNew={newChat}
          onChange={changeChat}
        />

        <div className="flex min-h-0 min-w-0 flex-1 flex-col">
          <div className="flex min-h-10 shrink-0 items-center gap-2 border-b px-3">
            <ChatSidebarToggle />
            <span className="min-w-0 truncate text-sm font-medium">{threadTitle(thread)}</span>
          </div>
          <Conversation key={thread.id}>
            <ConversationContent aria-label="Conversation">
              {turns.length === 0 && (
                <div className="flex flex-col items-center gap-4 pt-12 text-center sm:pt-[10vh]">
                  <h1 className="text-3xl font-medium tracking-tight sm:text-4xl">Analyze a meal</h1>
                  <p className="text-sm text-muted-foreground">Upload a meal photo for a nutrition breakdown, or ask a question.</p>
                  <div className="flex flex-wrap justify-center gap-2">
                    {suggestions.map((text) => <Suggestion key={text} suggestion={text} onClick={() => setSeed({ text })} />)}
                  </div>
                </div>
              )}
              {unavailable && (
                <Alert variant="destructive">
                  <CircleAlert aria-hidden="true" />
                  <AlertDescription>
                    <p>{unavailable}</p>
                    <Button type="button" variant="outline" size="sm" onClick={retry}>Retry Connection</Button>
                  </AlertDescription>
                </Alert>
              )}
              {turns.map((entry) => {
                const work = entry.kind === "pending" ? entry.work
                  : entry.kind === "report" ? "photo" : entry.analysisId ? "meal" : "text";
                const animate = entry.id === revealing;
                return (
                  <div key={entry.id} className="flex min-w-0 flex-col gap-3">
                    {entry.question && (
                      <Message from="user">
                        <MessageContent className="whitespace-pre-wrap wrap-anywhere">
                          {preview?.turnId === entry.id && (
                            <Attachments variant="grid">
                              <Attachment data={{ ...preview.image, id: entry.id }}><AttachmentPreview /></Attachment>
                            </Attachments>
                          )}
                          {entry.question}
                        </MessageContent>
                      </Message>
                    )}
                    <Message from="assistant">
                      <MessageContent className="min-w-0">
                        {(entry.kind === "pending" || entry.answer) && (
                          <TurnProgress work={work} waiting={entry.kind === "pending"} />
                        )}
                        {entry.kind !== "pending" && <>
                          {entry.answer && (
                            <TypingReply text={entry.answer} animate={animate} onDone={() => {
                              setRevealing((current) => current === entry.id ? null : current);
                            }} />
                          )}
                          {entry.kind === "report" && !animate && (
                            entry.id !== latest?.id ? (
                              <a href={reportLocation(entry.analysisId).href} className="text-sm underline">Open Meal Report</a>
                            ) : reportState?.kind === "ready" ? (
                              <MealReport
                                key={entry.analysisId}
                                report={reportState.report}
                                onUpdate={saveReport}
                                onDelete={() => removeReport(entry.analysisId)}
                              />
                            ) : reportState?.kind === "error" ? (
                              <Alert variant="destructive"><AlertDescription>{reportState.message}</AlertDescription></Alert>
                            ) : (
                              <p role="status" className="text-sm text-muted-foreground">Opening the meal report</p>
                            )
                          )}
                        </>}
                      </MessageContent>
                    </Message>
                  </div>
                );
              })}
              {failure && <Alert variant="destructive"><AlertDescription>{failure}</AlertDescription></Alert>}
            </ConversationContent>
          </Conversation>
          <div className="mx-auto w-full max-w-3xl shrink-0 px-4 pt-3 pb-4 sm:px-6">
            <ChatComposer
              key={thread.id}
              active={active}
              busy={Boolean(pending)}
              ready={Boolean(metadata)}
              maxUploadMb={metadata?.max_upload_mb ?? 10}
              maxMessageLength={metadata?.max_chat_message_length ?? 0}
              maxContextLength={metadata?.max_context_length ?? 0}
              onSend={send}
              seed={seed}
            />
            {storageUnavailable && <p className="mt-2 text-xs text-muted-foreground">This browser could not save your chats.</p>}
          </div>
        </div>
      </SidebarProvider>
    </main>
  );
}
