import { useEffect, useState } from "react";
import { Link, Navigate, useParams } from "react-router-dom";

import { ResultView } from "../components/ResultViews";
import { Card, Notice, Spinner } from "../components/ui";
import { api, ApiError, type Job, type StoredAnswer } from "../lib/api";
import { useAuth } from "../lib/auth";

/** One stored answer from the history: the record of what was said (ADR 0033). */
export function AnswerPage() {
  const { answerId = "" } = useParams();
  const { user, loading } = useAuth();
  const [stored, setStored] = useState<StoredAnswer | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!user) return;
    api
      .answer(answerId)
      .then(setStored)
      .catch((caught) => setError(caught instanceof ApiError ? caught.message : "could not load this answer"));
  }, [answerId, user]);

  if (loading) return <Spinner label="Loading…" />;
  if (!user) return <Navigate to="/login" replace />;
  if (error)
    return (
      <Notice tone="stop" role="alert">
        {error} <Link to="/history">Back to your answers</Link>
      </Notice>
    );
  if (!stored) return <Spinner label="Loading…" />;

  // A stored turn rendered the same way a live one is.
  const asJob: Job = {
    id: stored.job_id,
    status: "done",
    question: stored.question,
    today: stored.today,
    turns: 1,
    steps: [],
    result: stored.result,
    error: null,
    created_at: stored.created_at,
    updated_at: stored.created_at,
    poll_after_ms: null,
    answer_id: stored.id,
  };
  return (
    <article>
      <nav className="breadcrumb" aria-label="Breadcrumb">
        <Link to="/history">Your answers</Link>
        <span aria-hidden="true">/</span>
        <span>Asked {new Date(stored.created_at).toLocaleString()}</span>
      </nav>
      <h1 className="answer-title">{stored.question}</h1>
      <Card>
        {stored.status === "needs_clarification" ? (
          <p className="muted">This question stopped to ask which place you meant.</p>
        ) : (
          <ResultView job={asJob} onResumed={() => undefined} shareSlug={stored.share_slug} />
        )}
      </Card>
    </article>
  );
}
