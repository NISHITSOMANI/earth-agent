import { useCallback, useRef, useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";

import { JobCard } from "../components/JobCard";
import { Button, Card, Notice } from "../components/ui";
import { ApiError, newRequestId, submitWithRetry, type Job } from "../lib/api";
import { useAuth } from "../lib/auth";
import { ANSWERABLE_EXAMPLES } from "../lib/examples";
import { useWake } from "../lib/wake";

const MAX_CHARS = 500;

function resetDate(iso: string): string {
  return new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });
}

export function AskPage() {
  const { user, quota, loading, refresh } = useAuth();
  const wake = useWake();
  const [slow, setSlow] = useState(false);
  const navigate = useNavigate();
  const [question, setQuestion] = useState("");
  const [jobs, setJobs] = useState<Job[]>([]);
  const [sending, setSending] = useState<string | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);

  const ask = useCallback(
    async (text: string) => {
      const trimmed = text.trim();
      if (!trimmed) return;
      setError(null);
      setSending(trimmed);
      setSlow(false);
      const slowTimer = window.setTimeout(() => setSlow(true), 1500);
      try {
        // Typed while the server was waking? Queue it until it answers (P4-12).
        await wake.whenAwake();
        const job = await submitWithRetry(trimmed, newRequestId());
        setJobs((current) => [...current, job]);
        setQuestion("");
      } catch (caught) {
        const apiError = caught instanceof ApiError ? caught : new ApiError(0, "unknown", "could not send the question");
        if (apiError.code === "not_signed_in") {
          navigate("/login", { state: { from: "/" } });
          return;
        }
        setError(apiError);
      } finally {
        window.clearTimeout(slowTimer);
        setSending(null);
        void refresh().catch(() => undefined);
      }
    },
    [navigate, refresh, wake],
  );

  const onSettled = useCallback(() => void refresh().catch(() => undefined), [refresh]);

  function onSubmit(event: FormEvent) {
    event.preventDefault();
    void ask(question);
  }

  if (loading) return <p className="muted">Loading…</p>;

  return (
    <div>
      <h1>Ask about rainfall or temperature</h1>
      <p className="muted">
        For any Indian district or state, from 1998 to a few days ago. Every number is computed from NASA satellite
        and reanalysis data by tested code, and comes with its dataset, version, DOI and a notebook that reproduces it.
      </p>

      {jobs.map((job) => (
        <JobCard key={job.id} initial={job} onSettled={onSettled} onAsk={(q) => void ask(q)} />
      ))}

      {sending ? (
        <Card aria-label="Sending">
          <p className="question">
            <span className="muted">You asked</span>
            <br />
            <strong>{sending}</strong>
          </p>
          <p className="row" role="status">
            <span className="spinner" aria-hidden="true" />{" "}
            {wake.state !== "awake"
              ? "Queued - it will be sent as soon as the server is awake."
              : slow
                ? "Still sending - the server may be waking up from idle; this can take up to a minute."
                : "Sending your question…"}
          </p>
        </Card>
      ) : null}

      {!user ? (
        <Card>
          <h2>Sign in to ask</h2>
          <p>
            A free account includes 20 answers a month. <Link to="/signup">Create one</Link> or{" "}
            <Link to="/login">sign in</Link>.
          </p>
        </Card>
      ) : (
        <Card aria-label="Ask a question">
          {error ? (
            <Notice tone={error.code === "at_capacity" || error.code === "quota_exceeded" ? "warn" : "stop"} role="alert">
              {error.message}
            </Notice>
          ) : null}
          <form onSubmit={onSubmit}>
            <div className="field">
              <label htmlFor="question">Your question</label>
              <textarea
                id="question"
                ref={inputRef}
                className="textarea"
                value={question}
                maxLength={MAX_CHARS}
                aria-describedby="question-hint"
                onChange={(event) => setQuestion(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Enter" && !event.shiftKey) {
                    event.preventDefault();
                    void ask(question);
                  }
                }}
              />
              <span id="question-hint" className="hint">
                One place, one variable (rainfall or temperature) and one period works best.
              </span>
            </div>
            <div className="row">
              <Button type="submit" disabled={!question.trim() || sending !== null}>
                Ask
              </Button>
              {quota ? (
                <span className="muted">
                  {quota.remaining} of {quota.limit} answers left this month · resets {resetDate(quota.resets_at)} (UTC)
                </span>
              ) : null}
            </div>
          </form>
        </Card>
      )}

      <section aria-labelledby="examples-title">
        <h2 id="examples-title">Examples</h2>
        <ul className="examples">
          {ANSWERABLE_EXAMPLES.map((example) => (
            <li key={example}>
              <Button
                variant="link"
                onClick={() => {
                  setQuestion(example);
                  inputRef.current?.focus();
                }}
              >
                {example}
              </Button>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
