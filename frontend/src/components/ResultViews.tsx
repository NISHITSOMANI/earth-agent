import { useState } from "react";

import { api, ApiError, type Job, type TurnResult } from "../lib/api";
import { AnswerView } from "./AnswerView";
import { RefusalView } from "./RefusalView";
import { ShareControls } from "./ShareControls";
import { Button, Notice } from "./ui";

export function CannotAnswerView({ result }: { result: TurnResult }) {
  return (
    <Notice tone="warn">
      <p>
        <strong>No number today.</strong> The question is in scope, but the answer was withheld rather than shown
        with a figure we could not stand behind.
      </p>
      <p>{result.message}</p>
      <p className="muted">Reason code: {result.reason_code}</p>
    </Notice>
  );
}

export function ClarifyView({ job, onResumed }: { job: Job; onResumed: (job: Job) => void }) {
  const clarification = job.result?.clarification;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!clarification) return null;

  async function choose(index: number) {
    setBusy(true);
    setError(null);
    try {
      onResumed(await api.clarify(job.id, index));
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "could not send your choice; please try again");
      setBusy(false);
    }
  }

  const isRewrite = clarification.kind === "rewrite";

  return (
    <div className="stack">
      {isRewrite ? (
        <Notice tone="info">
          <p>
            <strong>Did we read your question right?</strong> We couldn't read it as written, so the local AI model
            reworded it:
          </p>
          <blockquote className="rewrite">{clarification.rewritten_question}</blockquote>
          <p className="muted">
            Nothing is computed until you say yes. The AI only rewords the question; every number still comes from
            the NASA data.
          </p>
        </Notice>
      ) : (
        <Notice tone="info">
          <p>
            <strong>Which place did you mean?</strong> {clarification.question}
          </p>
          <p className="muted">
            More than one place has this name. We ask instead of guessing, because a guess would give a confident
            answer for the wrong place.
          </p>
        </Notice>
      )}
      <div className="row" role="group" aria-label={isRewrite ? "Confirm the reworded question" : "Choose a place"}>
        {clarification.options.map((option) => (
          <Button key={option.index} variant="secondary" disabled={busy} onClick={() => void choose(option.index)}>
            {option.label}
          </Button>
        ))}
      </div>
      {error ? (
        <Notice tone="stop" role="alert">
          {error}
        </Notice>
      ) : null}
    </div>
  );
}

export function ResultView({
  job,
  onResumed,
  onAsk,
  shareSlug = null,
}: {
  job: Job;
  onResumed: (job: Job) => void;
  onAsk?: (q: string) => void;
  /** Already shared? (a stored answer from the history) */
  shareSlug?: string | null;
}) {
  if (job.status === "failed") {
    return (
      <Notice tone="stop" role="alert">
        <p>
          <strong>Something went wrong on our side.</strong> {job.error?.message}
        </p>
        <p className="muted">Reference: job {job.id}</p>
      </Notice>
    );
  }
  const result = job.result;
  if (!result) return null;
  switch (result.status) {
    case "answered":
      return result.answer ? (
        <>
          <AnswerView answer={result.answer} answerId={job.answer_id ?? null} />
          {job.answer_id ? <ShareControls answerId={job.answer_id} initialSlug={shareSlug} /> : null}
        </>
      ) : null;
    case "refused":
      return <RefusalView result={result} onAsk={onAsk} />;
    case "cannot_answer":
      return <CannotAnswerView result={result} />;
    case "needs_clarification":
      return <ClarifyView job={job} onResumed={onResumed} />;
  }
}
