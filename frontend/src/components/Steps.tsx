import type { Step } from "../lib/api";

const STATE_TEXT: Record<Step["state"], string> = {
  pending: "Not started",
  running: "In progress",
  waiting: "Waiting for your choice",
  done: "Done",
  skipped: "Not needed",
};

function seconds(ms: number | null): string {
  if (ms === null) return "";
  return ms < 1000 ? ` in ${Math.max(ms, 1)} ms` : ` in ${(ms / 1000).toFixed(1)} s`;
}

/**
 * The job's real progress: one line per graph node, exactly as the server
 * reports it (ADR 0031 - there is no invented progress bar).
 */
export function Steps({ steps, active }: { steps: Step[]; active: boolean }) {
  return (
    <ol className="steps" aria-label="Progress" aria-live={active ? "polite" : "off"}>
      {steps.map((step) => (
        <li key={step.name} className={`step step-${step.state}`}>
          <span className="step-marker" aria-hidden="true">
            {step.state === "running" ? <span className="spinner" /> : step.state === "done" ? "✓" : step.state === "waiting" ? "?" : "·"}
          </span>
          <span className="step-label">{step.label}</span>
          <span className="step-state">
            {STATE_TEXT[step.state]}
            {step.state === "done" ? seconds(step.duration_ms) : ""}
          </span>
        </li>
      ))}
    </ol>
  );
}
