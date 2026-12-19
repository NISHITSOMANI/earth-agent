import { useCallback, useEffect, useState } from "react";
import { Link, Navigate, useLocation, useNavigate, useParams } from "react-router-dom";

import { IconArrowRight } from "../components/icons";
import { JobCard } from "../components/JobCard";
import { ButtonLink, Card, Notice, Spinner } from "../components/ui";
import { api, ApiError, type Job } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useAsk } from "../lib/useAsk";

/**
 * One question on its own page: its progress, then its answer. A new question
 * never joins this page; it opens a page of its own.
 */
export function QuestionPage() {
  const { jobId = "" } = useParams();
  // A fresh page per question, even when one question page opens another.
  return <QuestionView key={jobId} jobId={jobId} />;
}

function QuestionView({ jobId }: { jobId: string }) {
  const location = useLocation();
  const navigate = useNavigate();
  const { user, loading, refresh } = useAuth();
  const { ask, sending, error: askError } = useAsk();
  // Just asked? The Ask page hands over the job, so nothing is fetched twice.
  const [handed] = useState<Job | null>(() => {
    const job = (location.state as { job?: Job } | null)?.job;
    return job && job.id === jobId ? job : null;
  });
  const [job, setJob] = useState<Job | null>(handed);
  const [error, setError] = useState<string | null>(null);

  // Forget the handed-over copy, so a reload shows the job as it is now.
  useEffect(() => {
    if (handed) navigate(".", { replace: true, state: null });
  }, [handed, navigate]);

  useEffect(() => {
    if (handed || !user) return;
    const controller = new AbortController();
    api
      .job(jobId, controller.signal)
      .then(setJob)
      .catch((caught) => {
        if (controller.signal.aborted) return;
        setError(caught instanceof ApiError ? caught.message : "could not load this question");
      });
    return () => controller.abort();
  }, [handed, jobId, user]);

  const onSettled = useCallback(() => void refresh().catch(() => undefined), [refresh]);

  if (loading) return <Spinner label="Loading…" />;
  if (!user) return <Navigate to="/login" replace state={{ from: location.pathname }} />;

  return (
    <div className="question-page">
      <nav className="breadcrumb" aria-label="Breadcrumb">
        <Link to="/">Ask</Link>
        <span aria-hidden="true">/</span>
        <span>This question</span>
      </nav>
      {error ? (
        <Notice tone="stop" role="alert">
          {error} <Link to="/">Ask a new question</Link>
        </Notice>
      ) : !job ? (
        <Spinner label="Loading…" />
      ) : (
        <JobCard key={job.id} initial={job} onSettled={onSettled} onAsk={(q) => void ask(q)} />
      )}
      {askError ? (
        <Notice tone="stop" role="alert">
          {askError.message}
        </Notice>
      ) : null}
      {sending ? (
        <Card aria-label="Sending" className="job-card">
          <p className="row" role="status">
            <span className="spinner" aria-hidden="true" /> Opening a new question: “{sending}”…
          </p>
        </Card>
      ) : null}
      <div className="question-page-actions">
        <ButtonLink to="/">
          Ask a new question
          <IconArrowRight size={18} />
        </ButtonLink>
        <ButtonLink to="/history" variant="secondary">
          Your answers
        </ButtonLink>
      </div>
    </div>
  );
}
