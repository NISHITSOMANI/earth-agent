import type { Step } from "../lib/api";
import { IconCheck } from "./icons";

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

function Marker({ state }: { state: Step["state"] }) {
  if (state === "running") return <span className="spinner" />;
  if (state === "done") return <IconCheck size={14} strokeWidth={2.5} />;
  if (state === "waiting") return <span className="step-q">?</span>;
  return null;
}

/**
 * The job's real progress: one line per graph node, exactly as the server
 * reports it (ADR 0031 - there is no invented progress bar).
 */
export function Steps({ steps, active }: { steps: Step[]; active: boolean }) {
  if (steps.length === 0) return null;
  return (
    <ol className="steps" aria-label="Progress" aria-live={active ? "polite" : "off"}>
      {steps.map((step) => (
        <li key={step.name} className={`step step-${step.state}`}>
          <span className="step-marker" aria-hidden="true">
            <Marker state={step.state} />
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
