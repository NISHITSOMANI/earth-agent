/**
 * Cold-start handling (P4-12, ADR 0035).
 *
 * The API runs on a free serverless tier that sleeps when idle (ADR 0008).
 * The first request after a quiet spell can take seconds while it wakes. This
 * provider measures that instead of hiding it:
 *
 * - On load it pings /api/health. If no answer within ``slowMs`` it reports
 *   ``waking`` - the app shows a "waking up the server" banner.
 * - Failures (network errors, gateway 5xx while the function starts) are
 *   retried with backoff for up to ``giveUpMs``, then ``unreachable`` with a
 *   retry button - never an endless spinner.
 * - ``whenAwake()`` lets the Ask page queue a question typed while waking and
 *   send it the moment the server answers.
 */
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";

import { api } from "./api";

export type WakeState = "checking" | "waking" | "awake" | "unreachable";

interface Wake {
  state: WakeState;
  /** Resolves as soon as the server has answered a health check. */
  whenAwake: () => Promise<void>;
  retry: () => void;
}

const WakeContext = createContext<Wake | null>(null);

const sleep = (ms: number) => new Promise((resolve) => window.setTimeout(resolve, ms));

export function WakeProvider({
  children,
  slowMs = 1500,
  giveUpMs = 120_000,
  firstRetryMs = 1000,
}: {
  children: ReactNode;
  slowMs?: number;
  giveUpMs?: number;
  firstRetryMs?: number;
}) {
  const [state, setState] = useState<WakeState>("checking");
  const [round, setRound] = useState(0);
  const waiters = useRef<(() => void)[]>([]);
  const stateRef = useRef(state);
  stateRef.current = state;

  useEffect(() => {
    let cancelled = false;
    const started = Date.now();
    const slow = window.setTimeout(() => {
      if (!cancelled) setState((current) => (current === "checking" ? "waking" : current));
    }, slowMs);

    (async () => {
      let delay = firstRetryMs;
      while (!cancelled) {
        try {
          await api.health();
          if (cancelled) return;
          setState("awake");
          waiters.current.splice(0).forEach((resolve) => resolve());
          return;
        } catch {
          if (cancelled) return;
          if (Date.now() - started >= giveUpMs) {
            setState("unreachable");
            return;
          }
          setState("waking");
          await sleep(delay);
          delay = Math.min(delay * 2, 8000);
        }
      }
    })();

    return () => {
      cancelled = true;
      window.clearTimeout(slow);
    };
  }, [round, slowMs, giveUpMs, firstRetryMs]);

  const whenAwake = useCallback(
    () => (stateRef.current === "awake" ? Promise.resolve() : new Promise<void>((resolve) => waiters.current.push(resolve))),
    [],
  );
  const retry = useCallback(() => {
    setState("checking");
    setRound((r) => r + 1);
  }, []);

  const value = useMemo(() => ({ state, whenAwake, retry }), [state, whenAwake, retry]);
  return <WakeContext.Provider value={value}>{children}</WakeContext.Provider>;
}

export function useWake(): Wake {
  const context = useContext(WakeContext);
  // Outside a provider (some component tests), behave as already awake.
  return context ?? { state: "awake", whenAwake: () => Promise.resolve(), retry: () => undefined };
}
