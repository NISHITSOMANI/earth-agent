import { useCallback, useRef, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";

import { IconArrowRight, IconDroplet, IconShield, IconSparkle, IconThermometer } from "../components/icons";
import { JobCard } from "../components/JobCard";
import { Button, ButtonLink, Card, Notice } from "../components/ui";
import { ApiError, newRequestId, submitWithRetry, type Job } from "../lib/api";
import { useAuth } from "../lib/auth";
import { ANSWERABLE_EXAMPLES } from "../lib/examples";
import { useWake } from "../lib/wake";

const MAX_CHARS = 500;

function resetDate(iso: string): string {
  return new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });
}

function exampleIcon(example: string) {
  return /temperature|hot|cold/i.test(example) ? <IconThermometer size={16} /> : <IconDroplet size={16} />;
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
        setJobs((current) => [job, ...current]);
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
    <div className="ask-page">
      <section className="hero">
        <p className="eyebrow eyebrow-pill">
          <IconSparkle size={16} /> NASA GPM IMERG · MERRA-2
        </p>
        <h1>Ask about rainfall or temperature</h1>
        <p className="hero-lead">
          For any Indian district or state, from 1998 to a few days ago. Every number is computed from NASA satellite
          and reanalysis data by tested code, and comes with its dataset, version, DOI and a notebook that reproduces
          it.
        </p>
      </section>

      {!user ? (
        <Card className="signin-prompt">
          <div className="signin-prompt-icon">
            <IconShield size={26} />
          </div>
          <div className="signin-prompt-text">
            <h2>Sign in to ask</h2>
            <p className="muted">A free account includes 20 answers a month. Refusals never count against it.</p>
          </div>
          <div className="signin-prompt-actions">
            <ButtonLink to="/signup">Create free account</ButtonLink>
            <ButtonLink to="/login" variant="secondary">
              Sign in
            </ButtonLink>
          </div>
        </Card>
      ) : (
        <Card aria-label="Ask a question" className="composer">
          {error ? (
            <Notice tone={error.code === "at_capacity" || error.code === "quota_exceeded" ? "warn" : "stop"} role="alert">
              {error.message}
            </Notice>
          ) : null}
          <form onSubmit={onSubmit}>
            <label htmlFor="question" className="composer-label">
              Your question
            </label>
            <textarea
              id="question"
              ref={inputRef}
              className="composer-input"
              value={question}
              maxLength={MAX_CHARS}
              rows={3}
              placeholder="e.g. How much rain fell in Pune during the 2023 monsoon?"
              aria-describedby="question-hint"
              onChange={(event) => setQuestion(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter" && !event.shiftKey) {
                  event.preventDefault();
                  void ask(question);
                }
              }}
            />
            <div className="composer-footer">
              <div className="composer-meta">
                <span id="question-hint" className="hint">
                  One place, one variable (rainfall or temperature) and one period works best.
                </span>
                {quota ? (
                  <span className="composer-quota">
                    {quota.remaining} of {quota.limit} answers left this month · resets {resetDate(quota.resets_at)} (UTC)
                  </span>
                ) : null}
              </div>
              <div className="composer-send">
                <span className="char-count" aria-hidden="true">
                  {question.length}/{MAX_CHARS}
                </span>
                <Button type="submit" disabled={!question.trim() || sending !== null}>
                  Ask
                  <IconArrowRight size={18} />
                </Button>
              </div>
            </div>
          </form>
        </Card>
      )}

      <section aria-labelledby="examples-title" className="examples-section">
        <h2 id="examples-title" className="section-title">
          Try an example
        </h2>
        <ul className="chips">
          {ANSWERABLE_EXAMPLES.map((example) => (
            <li key={example}>
              <button
                type="button"
                className="chip"
                onClick={() => {
                  setQuestion(example);
                  inputRef.current?.focus();
                }}
              >
                {exampleIcon(example)}
                {example}
              </button>
            </li>
          ))}
        </ul>
      </section>

      {sending || jobs.length > 0 ? (
        <section aria-labelledby="results-title" className="results">
          <h2 id="results-title" className="section-title">
            Your questions
          </h2>
          {sending ? (
            <Card aria-label="Sending" className="job-card">
              <p className="question">
                <span className="question-label">You asked</span>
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
          {jobs.map((job) => (
            <JobCard key={job.id} initial={job} onSettled={onSettled} onAsk={(q) => void ask(q)} />
          ))}
        </section>
      ) : null}
    </div>
  );
}
