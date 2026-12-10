import { useState } from "react";
import type { FormEvent } from "react";
import { CircleAlert, LogIn, UserPlus } from "lucide-react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { accountApi, accountErrorMessage, type Session } from "@/lib/account";

type Mode = "login" | "register";

export function AuthPanel({ onSession, message }: { onSession: (session: Session) => void; message?: string }) {
  const [mode, setMode] = useState<Mode>("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const session = mode === "login"
        ? await accountApi.login(email.trim(), password)
        : await accountApi.register(email.trim(), password, displayName.trim());
      onSession(session);
    } catch (failure) {
      setError(accountErrorMessage(failure));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mx-auto w-full max-w-md px-4 py-10 sm:px-6">
      <Card>
        <CardHeader>
          <CardTitle>{mode === "login" ? "Sign in" : "Create an account"}</CardTitle>
          <CardDescription>
            {message ?? "Your meals, daily score and diet plan are linked to your account."}
          </CardDescription>
        </CardHeader>
        <CardContent>
          <div className="mb-5 grid grid-cols-2 gap-1 rounded-lg bg-secondary p-1" role="tablist" aria-label="Account action">
            <Button
              type="button" role="tab" aria-selected={mode === "login"}
              variant={mode === "login" ? "default" : "ghost"} size="sm"
              onClick={() => { setMode("login"); setError(null); }}
            >
              <LogIn aria-hidden="true" /> Sign in
            </Button>
            <Button
              type="button" role="tab" aria-selected={mode === "register"}
              variant={mode === "register" ? "default" : "ghost"} size="sm"
              onClick={() => { setMode("register"); setError(null); }}
            >
              <UserPlus aria-hidden="true" /> Register
            </Button>
          </div>

          <form className="flex flex-col gap-4" onSubmit={submit}>
            {mode === "register" && (
              <div className="flex flex-col gap-1.5">
                <Label htmlFor="display-name">Name</Label>
                <Input id="display-name" value={displayName} autoComplete="name" required
                  onChange={(event) => setDisplayName(event.target.value)} />
              </div>
            )}
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="email">Email</Label>
              <Input id="email" type="email" value={email} autoComplete="email" required
                onChange={(event) => setEmail(event.target.value)} />
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="password">Password</Label>
              <Input id="password" type="password" value={password} required
                autoComplete={mode === "login" ? "current-password" : "new-password"}
                minLength={mode === "register" ? 10 : 1}
                onChange={(event) => setPassword(event.target.value)} />
              {mode === "register" && (
                <p className="text-xs text-muted-foreground">
                  At least 10 characters, with letters and a digit or symbol.
                </p>
              )}
            </div>
            {error && (
              <Alert variant="destructive">
                <CircleAlert aria-hidden="true" />
                <AlertDescription>{error}</AlertDescription>
              </Alert>
            )}
            <Button type="submit" disabled={busy}>
              {busy ? "Working…" : mode === "login" ? "Sign in" : "Create account"}
            </Button>
          </form>
          <p className="mt-4 text-xs leading-relaxed text-muted-foreground">
            This is a local account on this deployment. Passwords are stored as Argon2 hashes and the
            session cookie is HttpOnly; no third-party identity service is involved.
          </p>
        </CardContent>
      </Card>
    </div>
  );
}
