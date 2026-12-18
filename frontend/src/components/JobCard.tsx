import { useEffect, useRef } from "react";

import { isActive, type Job } from "../lib/api";
import { useJob } from "../lib/useJob";
import { ResultView } from "./ResultViews";
import { Steps } from "./Steps";
import { Card, Notice } from "./ui";

/** One question and everything that happened to it, updating live. */
export function JobCard({ initial, onSettled, onAsk }: { initial: Job; onSettled?: () => void; onAsk?: (q: string) => void }) {
  const { job, setJob, error } = useJob(initial);
  const active = isActive(job);

  return (
    <Card as="article" aria-label={`Question: ${job.question}`} className="job-card">
      <p className="question">
        <span className="question-label">You asked</span>
        <strong>{job.question}</strong>
        {job.result?.rewritten_question ? (
          <span className="question-rewrite">
            <span className="muted">Answered as (you confirmed):</span> {job.result.rewritten_question}
          </span>
        ) : null}
      </p>
      <Steps steps={job.steps} active={active} />
      {error && active ? (
        <Notice tone="warn" role="status">
          Still trying to reach the server ({error.message}). Your question is safe; it will keep running.
        </Notice>
      ) : null}
      {!active ? (
        <ResultView
          job={job}
          onAsk={onAsk}
          onResumed={(next) => {
            setJob(next);
            onSettled?.();
          }}
        />
      ) : null}
      <SettledEffect active={active} onSettled={onSettled} />
    </Card>
  );
}

/** Calls ``onSettled`` once each time the job goes from active to at rest. */
function SettledEffect({ active, onSettled }: { active: boolean; onSettled?: () => void }) {
  const wasActive = useRef(active);
  useEffect(() => {
    if (wasActive.current && !active) onSettled?.();
    wasActive.current = active;
  }, [active, onSettled]);
  return null;
}
