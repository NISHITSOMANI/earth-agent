import { useCallback, useState } from "react";
import { useNavigate } from "react-router-dom";

import { ApiError, newRequestId, submitWithRetry, type Job } from "./api";
import { useAuth } from "./auth";
import { useWake } from "./wake";

/** Where one question lives: each question gets its own page, never a shared thread. */
export function questionPath(jobId: string): string {
  return `/questions/${encodeURIComponent(jobId)}`;
}

/**
 * Send a question and open its own page. Every question is a fresh chat:
 * nothing asked before is shown with it, so an answer can never be read
 * against the wrong question.
 */
export function useAsk() {
  const { refresh } = useAuth();
  const wake = useWake();
  const navigate = useNavigate();
  const [sending, setSending] = useState<string | null>(null);
  const [slow, setSlow] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);

  const ask = useCallback(
    async (text: string): Promise<boolean> => {
      const trimmed = text.trim();
      if (!trimmed) return false;
      setError(null);
      setSending(trimmed);
      setSlow(false);
      const slowTimer = window.setTimeout(() => setSlow(true), 1500);
      let job: Job | null = null;
      try {
        // Typed while the server was waking? Queue it until it answers (P4-12).
        await wake.whenAwake();
        job = await submitWithRetry(trimmed, newRequestId());
      } catch (caught) {
        const apiError = caught instanceof ApiError ? caught : new ApiError(0, "unknown", "could not send the question");
        if (apiError.code === "not_signed_in") {
          navigate("/login", { state: { from: "/" } });
          return false;
        }
        setError(apiError);
      } finally {
        window.clearTimeout(slowTimer);
        setSending(null);
        void refresh().catch(() => undefined);
      }
      if (!job) return false;
      navigate(questionPath(job.id), { state: { job } });
      return true;
    },
    [navigate, refresh, wake],
  );

  return { ask, sending, slow, error, wakeState: wake.state };
}
