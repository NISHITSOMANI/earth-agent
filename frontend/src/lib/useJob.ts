import { useEffect, useRef, useState } from "react";

import { api, ApiError, isActive, type Job } from "./api";

/**
 * Follow a job until it is at rest, polling at the interval the server asks
 * for (``poll_after_ms``). Returns the latest job and any polling error.
 *
 * ``initial`` is the job as the submit call returned it: in the serverless
 * ``inline`` mode that is already finished (ADR 0031), so no poll happens.
 */
export function useJob(initial: Job) {
  const [job, setJob] = useState<Job>(initial);
  const [error, setError] = useState<ApiError | null>(null);
  const failures = useRef(0);

  // A new turn (e.g. after answering a clarification) replaces the job.
  useEffect(() => setJob(initial), [initial]);

  useEffect(() => {
    if (!isActive(job)) return;
    const controller = new AbortController();
    const delay = job.poll_after_ms ?? 500;
    const timer = window.setTimeout(async () => {
      try {
        const next = await api.job(job.id, controller.signal);
        failures.current = 0;
        setError(null);
        setJob(next);
      } catch (caught) {
        if (controller.signal.aborted) return;
        failures.current += 1;
        const apiError =
          caught instanceof ApiError ? caught : new ApiError(0, "network_error", "lost contact with the server");
        setError(apiError);
        // Keep trying through brief blips (a waking server, a dropped
        // connection), backing off; give up only on a definite answer.
        if (apiError.status === 404 || apiError.status === 401) return;
        setJob((current) => ({ ...current, poll_after_ms: Math.min(8000, delay * 2) }));
      }
    }, delay);
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [job]);

  return { job, setJob, error };
}
