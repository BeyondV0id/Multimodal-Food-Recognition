import { useEffect, useState } from "react";
import { ScanLine } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { AuthPanel } from "@/components/auth-panel";
import { ChatWorkspace } from "@/components/chat-workspace";
import { Dashboard } from "@/components/dashboard";
import { DietPlan } from "@/components/diet-plan";
import { ProfileForm } from "@/components/profile-form";
import { accountApi, type Session } from "@/lib/account";
import { errorMessage, mealApi, type ProviderMetadata } from "@/lib/api";
import { reportLocation } from "@/lib/chat-threads";

type ApiStatus = { kind: "connecting" } | { kind: "ready"; metadata: ProviderMetadata } | { kind: "unavailable"; reason: string };
type View = "analyze" | "account" | "dashboard" | "plan" | "profile";

function modeLabel(status: ApiStatus) {
  if (status.kind === "connecting") return "Connecting";
  if (status.kind === "unavailable") return "API unavailable";
  return status.metadata.mock_mode ? "Offline demo" : "Live analysis";
}

export function App() {
  const [apiStatus, setApiStatus] = useState<ApiStatus>({ kind: "connecting" });
  const [connectionAttempt, setConnectionAttempt] = useState(0);
  const [session, setSession] = useState<Session | null>(null);
  const [view, setView] = useState<View>("analyze");

  useEffect(() => {
    const controller = new AbortController();
    void mealApi.meta(controller.signal).then(
      (metadata) => { if (!controller.signal.aborted) setApiStatus({ kind: "ready", metadata }); },
      (failure: unknown) => {
        if (!controller.signal.aborted) setApiStatus({ kind: "unavailable", reason: errorMessage(failure) });
      },
    );
    return () => controller.abort();
  }, [connectionAttempt]);

  useEffect(() => {
    let active = true;
    void accountApi.session().then(
      (value) => { if (active) setSession(value); },
      () => { if (active) setSession({ authenticated: false }); },
    );
    return () => { active = false; };
  }, []);

  function openView(target: View) {
    if (target !== "analyze" && target !== "account" && !session?.authenticated) {
      setView("account");
      return;
    }
    setView(target);
  }

  function handleSession(next: Session) {
    if (next.user?.id !== session?.user?.id) {
      window.history.replaceState(window.history.state, "", reportLocation());
    }
    setSession(next);
    setView(next.authenticated ? "dashboard" : "analyze");
  }

  async function signOut() {
    try {
      await accountApi.logout();
    } finally {
      window.history.replaceState(window.history.state, "", reportLocation());
      setSession({ authenticated: false });
      setView("analyze");
    }
  }

  const authenticated = session?.authenticated === true;
  const profile = session?.profile ?? null;

  const nav = (
    <nav className="flex items-center gap-0.5 overflow-x-auto" aria-label="Sections">
      <Button variant={view === "analyze" ? "secondary" : "ghost"} size="sm" onClick={() => setView("analyze")}>Chat</Button>
      <Button variant={view === "dashboard" ? "secondary" : "ghost"} size="sm" onClick={() => openView("dashboard")}>Dashboard</Button>
      <Button variant={view === "plan" ? "secondary" : "ghost"} size="sm" onClick={() => openView("plan")}>Diet plan</Button>
      <Button variant={view === "profile" ? "secondary" : "ghost"} size="sm" onClick={() => openView("profile")}>Profile</Button>
    </nav>
  );

  return (
    <div className="flex h-dvh flex-col">
      <a href="#main" className="skip-link">Skip to main content</a>
      <header className="shrink-0 border-b border-border">
        <div className="mx-auto flex min-h-14 w-full max-w-5xl flex-wrap items-center gap-x-4 gap-y-2 px-4 py-2 sm:px-6">
          <div className="flex items-center gap-2.5">
            <span className="grid size-7 place-items-center rounded-md bg-primary text-primary-foreground"><ScanLine size={16} aria-hidden="true" /></span>
            <span className="font-medium whitespace-nowrap tracking-tight">Meal Analysis</span>
          </div>
          {nav}
          <div className="ml-auto flex items-center gap-2">
            <Badge variant="outline" className="api-status" role="status">
              <span className={`status-dot ${apiStatus.kind}`} aria-hidden="true" />{modeLabel(apiStatus)}
            </Badge>
            {authenticated ? (
              <div className="flex items-center gap-1">
                <span className="hidden max-w-28 truncate text-xs text-muted-foreground sm:inline">{session?.user?.display_name}</span>
                <Button variant="ghost" size="sm" onClick={signOut}>Sign out</Button>
              </div>
            ) : (
              <Button variant="outline" size="sm" onClick={() => setView("account")}>Sign in</Button>
            )}
          </div>
        </div>
      </header>

      {session ? (
        <ChatWorkspace
          key={session.user?.id ?? "guest"}
          storageKey={"meal-threads:v1:" + (session.user?.id ?? "guest")}
          active={view === "analyze"}
          metadata={apiStatus.kind === "ready" ? apiStatus.metadata : null}
          unavailable={apiStatus.kind === "unavailable" ? apiStatus.reason : undefined}
          retry={() => {
            setApiStatus({ kind: "connecting" });
            setConnectionAttempt((attempt) => attempt + 1);
          }}
        />
      ) : view === "analyze" ? (
        <main id="main" className="mx-auto w-full max-w-3xl px-4 py-8" role="status">Opening chats</main>
      ) : null}

      {view !== "analyze" && (
        <main id="main" className="min-h-0 flex-1 overflow-y-auto">
          {(!authenticated && view !== "account") ? (
            <AuthPanel onSession={handleSession} message="Sign in to see your daily score, diet plan and saved meals." />
          ) : view === "account" && !authenticated ? (
            <AuthPanel onSession={handleSession} />
          ) : view === "dashboard" ? (
            <Dashboard />
          ) : view === "plan" ? (
            <DietPlan />
          ) : view === "profile" && profile ? (
            <div className="mx-auto w-full max-w-5xl px-4 py-8 sm:px-6">
              <ProfileForm
                key={`${profile.age}-${profile.weight_kg}-${profile.targets.kcal}`}
                profile={profile}
                onSaved={(updated) => setSession((previous) => previous ? { ...previous, profile: updated } : previous)}
              />
            </div>
          ) : (
            <Dashboard />
          )}
        </main>
      )}
    </div>
  );
}
