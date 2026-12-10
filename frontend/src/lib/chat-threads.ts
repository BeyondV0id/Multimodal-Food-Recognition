import { z } from "zod";
import { chatFocus } from "@/lib/api";

const turn = z.discriminatedUnion("kind", [
  z.object({
    kind: z.literal("reply"),
    id: z.string(),
    question: z.string(),
    answer: z.string(),
    focus: chatFocus.optional(),
    analysisId: z.string().optional(),
  }),
  z.object({
    kind: z.literal("report"),
    id: z.string(),
    question: z.string(),
    analysisId: z.string(),
    answer: z.string(),
  }),
]);

export const CHAT_TITLE_MAX_LENGTH = 100;
const chatTitle = z.string().trim().min(1).max(CHAT_TITLE_MAX_LENGTH);
const thread = z.object({
  id: z.string(),
  title: chatTitle.optional(),
  turns: z.array(turn),
  pinned: z.boolean().default(false),
  archived: z.boolean().default(false),
});
const workspace = z.object({
  activeId: z.string(),
  threads: z.array(thread),
  sidebarOpen: z.boolean().default(true),
});

export type ChatTurn = z.infer<typeof turn>;
export type ChatThread = z.infer<typeof thread>;
export type ChatWorkspaceState = z.infer<typeof workspace>;
type ChatEdit =
  | { kind: "rename"; title: string }
  | { kind: "pin"; pinned: boolean }
  | { kind: "archive"; archived: boolean };
export type ChatAction = ChatEdit | { kind: "delete" };

export function createThread(): ChatThread {
  return { id: crypto.randomUUID(), turns: [], pinned: false, archived: false };
}

export function updateThread(thread: ChatThread, action: ChatEdit): ChatThread {
  switch (action.kind) {
    case "rename": return { ...thread, title: action.title };
    case "pin": return { ...thread, pinned: action.pinned };
    case "archive": return { ...thread, archived: action.archived };
  }
}

export function latestReport(thread: ChatThread) {
  return [...thread.turns].reverse().find((entry) => entry.kind === "report");
}

export function threadTitle(thread: ChatThread) {
  if (thread.title) return thread.title;
  const first = thread.turns[0];
  return first?.question || (first?.kind === "report" ? "Meal report" : "New chat");
}

export function reportLocation(id?: string) {
  const url = new URL(window.location.href);
  if (id) url.searchParams.set("analysis", id);
  else url.searchParams.delete("analysis");
  return url;
}

export function loadWorkspace(key: string): ChatWorkspaceState {
  let existing: ChatWorkspaceState | undefined;
  try {
    const raw: unknown = JSON.parse(window.localStorage.getItem(key) ?? "null");
    const parsed = workspace.safeParse(raw);
    if (parsed.success) existing = parsed.data;
  } catch {
    // The workspace still works when storage is unavailable or contains invalid JSON.
  }
  const threads = existing?.threads ?? [];
  const sidebarOpen = existing?.sidebarOpen ?? true;
  const linkedId = new URL(window.location.href).searchParams.get("analysis");
  if (linkedId) {
    const linked = threads.find((chat) => chat.turns.some(
      (entry) => entry.kind === "report" && entry.analysisId === linkedId,
    ));
    if (linked && latestReport(linked)?.analysisId === linkedId) {
      return { activeId: linked.id, threads, sidebarOpen };
    }
    const imported = createThread();
    imported.turns.push({
      kind: "report", id: crypto.randomUUID(), question: "", answer: "", analysisId: linkedId,
    });
    return { activeId: imported.id, threads: [imported, ...threads], sidebarOpen };
  }
  const active = threads.find((chat) => chat.id === existing?.activeId)
    ?? threads.find((chat) => !chat.archived);
  if (active) return { activeId: active.id, threads, sidebarOpen };
  const fresh = createThread();
  return { activeId: fresh.id, threads: [fresh, ...threads], sidebarOpen };
}
