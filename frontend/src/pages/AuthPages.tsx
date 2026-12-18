import { useState, type FormEvent } from "react";
import { Link, Navigate, useLocation, useNavigate } from "react-router-dom";

import { IconCheck, IconCheckCircle, IconLogOut } from "../components/icons";
import { Avatar, Button, ButtonLink, Field, Notice, PasswordField } from "../components/ui";
import { ApiError } from "../lib/api";
import { useAuth } from "../lib/auth";

const MIN_PASSWORD = 10;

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
  const longEnough = password.length >= MIN_PASSWORD;
  return (
    <section className="auth-card" aria-labelledby="auth-title">
      <header className="auth-header">
        <h1 id="auth-title">{isLogin ? "Sign in" : "Create a free account"}</h1>
        <p className="muted">
          {isLogin
            ? "Welcome back. Sign in to ask questions and see your answers."
            : "A free account includes 20 answers a month. Refusals and clarifying questions never count against it."}
        </p>
      </header>
      {error ? (
        <Notice tone="stop" role="alert">
          {error}
        </Notice>
      ) : null}
      <form onSubmit={onSubmit} noValidate className="auth-form">
        <Field
          label="Email"
          type="email"
          autoComplete="email"
          placeholder="you@example.org"
          required
          value={email}
          onChange={(event) => setEmail(event.target.value)}
        />
        <PasswordField
          label="Password"
          autoComplete={isLogin ? "current-password" : "new-password"}
          required
          minLength={isLogin ? undefined : MIN_PASSWORD}
          placeholder={isLogin ? "Your password" : "At least 10 characters"}
          hint={
            isLogin ? undefined : (
              <span className={longEnough ? "requirement is-met" : "requirement"}>
                <IconCheck size={14} /> At least 10 characters. A short phrase works well.
              </span>
            )
          }
          value={password}
          onChange={(event) => setPassword(event.target.value)}
        />
        <Button type="submit" size="lg" className="btn-block" disabled={busy}>
          {busy ? "Please wait…" : isLogin ? "Sign in" : "Create account"}
        </Button>
      </form>
      <p className="auth-switch">
        {isLogin ? (
          <>
            New here?{" "}
            <Link to="/signup" state={location.state}>
              Create a free account
            </Link>
          </>
        ) : (
          <>
            Already have an account?{" "}
            <Link to="/login" state={location.state}>
              Sign in
            </Link>
          </>
        )}
      </p>
      {isLogin ? (
        <p className="auth-fineprint">
          Forgotten your password? Password reset is not available yet; contact the maintainer to have the account
          removed so you can sign up again.
        </p>
      ) : (
        <p className="auth-fineprint">
          Your password is stored only as an argon2id hash, never as you typed it. Your questions and answers are
          private unless you choose to share one.
        </p>
      )}
    </section>
  );
}

export function LoginPage() {
  return <AuthForm mode="login" />;
}

export function SignupPage() {
  return <AuthForm mode="signup" />;
}

/**
 * Signing out is a page of its own: it asks first, then says so plainly once
 * it has happened, with the way back in one click away.
 */
export function LogoutPage() {
  const { user, loading, logout } = useAuth();
  const navigate = useNavigate();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);

  if (loading) return null;

  if (done || !user) {
    return (
      <section className="auth-card auth-card-center" aria-labelledby="auth-title">
        <span className="auth-badge auth-badge-ok">
          <IconCheckCircle size={28} />
        </span>
        <h1 id="auth-title">You're signed out</h1>
        <p className="muted">
          {done
            ? "Your session has ended on this device. Your answers are kept for when you come back."
            : "You aren't signed in on this device."}
        </p>
        <div className="auth-actions">
          <ButtonLink to="/login" size="lg">
            Sign in again
          </ButtonLink>
          <ButtonLink to="/" variant="secondary" size="lg">
            Back to home
          </ButtonLink>
        </div>
      </section>
    );
  }

  async function onSignOut() {
    setBusy(true);
    setError(null);
    try {
      await logout();
      setDone(true);
    } catch (caught) {
      setError(describe(caught));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="auth-card auth-card-center" aria-labelledby="auth-title">
      <span className="auth-badge">
        <IconLogOut size={26} />
      </span>
      <h1 id="auth-title">Sign out?</h1>
      <div className="auth-who">
        <Avatar email={user.email} />
        <span>{user.email}</span>
      </div>
      <p className="muted">You'll need your password to sign in again. Your answers stay saved in your account.</p>
      {error ? (
        <Notice tone="stop" role="alert">
          {error}
        </Notice>
      ) : null}
      <div className="auth-actions">
        <Button size="lg" onClick={() => void onSignOut()} disabled={busy}>
          {busy ? "Signing out…" : "Sign out"}
        </Button>
        <Button size="lg" variant="secondary" onClick={() => navigate(-1)} disabled={busy}>
          Cancel
        </Button>
      </div>
    </section>
  );
}
