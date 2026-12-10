import { useRef, useState, type FormEvent } from "react";
import {
  ArchiveIcon, ArchiveRestoreIcon, ChevronDownIcon, EllipsisIcon, PencilIcon,
  PinIcon, PinOffIcon, PlusIcon, Trash2Icon,
} from "lucide-react";
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent,
  AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import {
  Dialog, DialogClose, DialogContent, DialogDescription, DialogFooter,
  DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Sidebar, SidebarContent, SidebarGroup, SidebarGroupContent, SidebarGroupLabel,
  SidebarHeader, SidebarMenu, SidebarMenuAction, SidebarMenuButton,
  SidebarMenuItem, SidebarTrigger, useSidebar,
} from "@/components/ui/sidebar";
import { CHAT_TITLE_MAX_LENGTH, threadTitle, type ChatAction, type ChatThread } from "@/lib/chat-threads";

export function ChatSidebarToggle() {
  const { isMobile, open, openMobile } = useSidebar();
  return <SidebarTrigger aria-expanded={isMobile ? openMobile : open} />;
}

function ChatActions({ chat, onChange }: {
  chat: ChatThread;
  onChange: (id: string, action: ChatAction) => void;
}) {
  const [dialog, setDialog] = useState<"rename" | "delete" | null>(null);
  const [draft, setDraft] = useState("");
  const trigger = useRef<HTMLButtonElement>(null);
  const openingDialog = useRef(false);
  const title = threadTitle(chat);
  const inputId = `chat-name-${chat.id}`;

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const name = draft.trim();
    if (!name) return;
    onChange(chat.id, { kind: "rename", title: name });
    setDialog(null);
  }

  function restoreFocus(event: Event) {
    event.preventDefault();
    openingDialog.current = false;
    trigger.current?.focus();
  }

  return (
    <>
      <DropdownMenu modal={false}>
        <DropdownMenuTrigger asChild>
          <SidebarMenuAction ref={trigger} aria-label={`Actions for ${title}`} title="Chat actions">
            <EllipsisIcon aria-hidden="true" />
          </SidebarMenuAction>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" onCloseAutoFocus={(event) => {
          if (openingDialog.current) event.preventDefault();
        }}>
          <DropdownMenuItem onSelect={() => {
            openingDialog.current = true;
            setDraft(title.slice(0, CHAT_TITLE_MAX_LENGTH));
            setDialog("rename");
          }}>
            <PencilIcon aria-hidden="true" /> Rename
          </DropdownMenuItem>
          {!chat.archived && (
            <DropdownMenuItem onSelect={() => onChange(chat.id, { kind: "pin", pinned: !chat.pinned })}>
              {chat.pinned ? <PinOffIcon aria-hidden="true" /> : <PinIcon aria-hidden="true" />}
              {chat.pinned ? "Unpin" : "Pin"}
            </DropdownMenuItem>
          )}
          <DropdownMenuItem onSelect={() => onChange(chat.id, { kind: "archive", archived: !chat.archived })}>
            {chat.archived ? <ArchiveRestoreIcon aria-hidden="true" /> : <ArchiveIcon aria-hidden="true" />}
            {chat.archived ? "Restore" : "Archive"}
          </DropdownMenuItem>
          <DropdownMenuSeparator />
          <DropdownMenuItem variant="destructive" onSelect={() => {
            openingDialog.current = true;
            setDialog("delete");
          }}>
            <Trash2Icon aria-hidden="true" /> Delete
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      <Dialog open={dialog === "rename"} onOpenChange={(open) => setDialog(open ? "rename" : null)}>
        <DialogContent onCloseAutoFocus={restoreFocus}>
          <form onSubmit={save} className="grid gap-4">
            <DialogHeader>
              <DialogTitle>Rename Chat</DialogTitle>
              <DialogDescription>Choose a name for this conversation.</DialogDescription>
            </DialogHeader>
            <div className="grid gap-2">
              <Label htmlFor={inputId}>Chat name</Label>
              <Input
                id={inputId}
                value={draft}
                onChange={(event) => setDraft(event.currentTarget.value)}
                maxLength={CHAT_TITLE_MAX_LENGTH}
                required
              />
            </div>
            <DialogFooter>
              <DialogClose asChild><Button type="button" variant="outline">Cancel</Button></DialogClose>
              <Button type="submit" disabled={!draft.trim()}>Save Name</Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
      <AlertDialog open={dialog === "delete"} onOpenChange={(open) => setDialog(open ? "delete" : null)}>
        <AlertDialogContent onCloseAutoFocus={restoreFocus}>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete Chat?</AlertDialogTitle>
            <AlertDialogDescription className="wrap-anywhere">
              This permanently removes “{title}” and its messages from this browser.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction variant="destructive" onClick={() => onChange(chat.id, { kind: "delete" })}>
              Delete Chat
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  );
}

type ThreadListProps = {
  chats: ChatThread[];
  activeId: string;
  onChoose: (id: string) => void;
  onChange: (id: string, action: ChatAction) => void;
};

function ThreadList({ chats, activeId, onChoose, onChange }: ThreadListProps) {
  return (
    <SidebarMenu>
      {chats.map((chat) => (
        <SidebarMenuItem key={chat.id}>
          <SidebarMenuButton
            type="button"
            isActive={chat.id === activeId}
            aria-current={chat.id === activeId ? "true" : undefined}
            title={threadTitle(chat)}
            onClick={() => onChoose(chat.id)}
          >
            <span>{threadTitle(chat)}</span>
          </SidebarMenuButton>
          <ChatActions chat={chat} onChange={onChange} />
        </SidebarMenuItem>
      ))}
    </SidebarMenu>
  );
}

export function ChatSidebar({ chats, activeId, onChoose, onNew, onChange }: ThreadListProps & {
  onNew: () => void;
}) {
  const { isMobile, open, setOpenMobile } = useSidebar();
  const pinned = chats.filter((chat) => chat.pinned && !chat.archived);
  const unpinned = chats.filter((chat) => !chat.pinned && !chat.archived);
  const archived = chats.filter((chat) => chat.archived);
  const listProps = {
    activeId,
    onChange,
    onChoose: (id: string) => {
      onChoose(id);
      setOpenMobile(false);
    },
  };

  return (
    <Sidebar
      collapsible="offcanvas"
      className="absolute h-full"
      role="complementary"
      aria-label="Chat threads"
      inert={!isMobile && !open ? true : undefined}
    >
      <SidebarHeader>
        {isMobile && <SidebarTrigger aria-label="Close sidebar" />}
        <SidebarMenu>
          <SidebarMenuItem>
            <SidebarMenuButton type="button" onClick={() => {
              onNew();
              setOpenMobile(false);
            }}>
              <PlusIcon aria-hidden="true" />
              <span>New Chat</span>
            </SidebarMenuButton>
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarHeader>
      <SidebarContent>
        {pinned.length > 0 && (
          <SidebarGroup>
            <SidebarGroupLabel>Pinned</SidebarGroupLabel>
            <SidebarGroupContent>
              <ThreadList {...listProps} chats={pinned} />
            </SidebarGroupContent>
          </SidebarGroup>
        )}
        <SidebarGroup>
          <SidebarGroupLabel>Chats</SidebarGroupLabel>
          <SidebarGroupContent>
            <ThreadList {...listProps} chats={unpinned} />
          </SidebarGroupContent>
        </SidebarGroup>
        {archived.length > 0 && (
          <SidebarGroup>
            <Collapsible defaultOpen={archived.some((chat) => chat.id === activeId)} className="group/archive">
              <CollapsibleTrigger asChild>
                <SidebarMenuButton type="button">
                  <ArchiveIcon aria-hidden="true" />
                  <span>Archived</span>
                  <ChevronDownIcon className="ml-auto group-data-[state=open]/archive:rotate-180" aria-hidden="true" />
                </SidebarMenuButton>
              </CollapsibleTrigger>
              <CollapsibleContent>
                <SidebarGroupContent>
                  <ThreadList {...listProps} chats={archived} />
                </SidebarGroupContent>
              </CollapsibleContent>
            </Collapsible>
          </SidebarGroup>
        )}
      </SidebarContent>
    </Sidebar>
  );
}
