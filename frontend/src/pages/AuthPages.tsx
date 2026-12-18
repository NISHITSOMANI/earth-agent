import { useState, type FormEvent } from "react";
import { Link, Navigate, useLocation, useNavigate } from "react-router-dom";

import { Button, Card, Field, Notice } from "../components/ui";
import { ApiError } from "../lib/api";
import { useAuth } from "../lib/auth";

function describe(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  return "something went wrong; please try again";
}

function AuthForm({ mode }: { mode: "login" | "signup" }) {
  const auth = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const next = (location.state as { from?: string } | null)?.from ?? "/";

  if (auth.user) return <Navigate to={next} replace />;

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (mode === "login") await auth.login(email, password);
      else await auth.signup(email, password);
      navigate(next, { replace: true });
    } catch (caught) {
      setError(describe(caught));
    } finally {
      setBusy(false);
    }
  }

  const isLogin = mode === "login";
  return (
    <Card aria-labelledby="auth-title">
      <h1 id="auth-title">{isLogin ? "Sign in" : "Create a free account"}</h1>
      {!isLogin ? (
        <p className="muted">
          A free account includes 20 answers a month. Refusals and clarifying questions never count against it.
        </p>
      ) : null}
      {error ? (
        <Notice tone="stop" role="alert">
          {error}
        </Notice>
      ) : null}
      <form onSubmit={onSubmit} noValidate>
        <Field
          label="Email"
          type="email"
          autoComplete="email"
          required
          value={email}
          onChange={(event) => setEmail(event.target.value)}
        />
        <Field
          label="Password"
          type="password"
          autoComplete={isLogin ? "current-password" : "new-password"}
          required
          minLength={isLogin ? undefined : 10}
          hint={isLogin ? undefined : "At least 10 characters. A short phrase works well."}
          value={password}
          onChange={(event) => setPassword(event.target.value)}
        />
        <Button type="submit" disabled={busy}>
          {busy ? "Please wait…" : isLogin ? "Sign in" : "Create account"}
        </Button>
      </form>
      <p className="muted" style={{ marginTop: "var(--space-4)" }}>
        {isLogin ? (
          <>
            New here? <Link to="/signup" state={location.state}>Create a free account</Link>.
          </>
        ) : (
          <>
            Already have an account? <Link to="/login" state={location.state}>Sign in</Link>.
          </>
        )}
      </p>
      {isLogin ? (
        <p className="muted">
          Forgotten your password? Password reset is not available yet; contact the maintainer to have the
          account removed so you can sign up again.
        </p>
      ) : null}
    </Card>
  );
}

export function LoginPage() {
  return <AuthForm mode="login" />;
}

export function SignupPage() {
  return <AuthForm mode="signup" />;
}
