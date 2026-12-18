import type { Answer } from "../lib/api";
import { Badge } from "./ui";

const CONFIDENCE_TONE: Record<string, "ok" | "warn" | "stop"> = { high: "ok", medium: "warn", low: "stop" };

/**
 * A composed answer, rendered as given. ``prose`` is shown verbatim: it has
 * passed the number guard on the server (ADR 0026), and rewording it here
 * would put text in front of the user that the guard never checked.
 */
export function AnswerView({ answer }: { answer: Answer; answerId: string | null }) {
  return (
    <div className="answer stack">
      <p className="answer-prose">{answer.prose}</p>
      <div className="row">
        <Badge tone={CONFIDENCE_TONE[answer.confidence] ?? "info"}>Confidence: {answer.confidence}</Badge>
        {answer.provenance ? <Badge tone="info">{answer.provenance.citable}</Badge> : null}
      </div>
      {answer.caveats.length > 0 ? (
        <section aria-label="Caveats">
          <h3>Caveats</h3>
          <ul>
            {answer.caveats.map((text) => (
              <li key={text}>{text}</li>
            ))}
          </ul>
        </section>
      ) : null}
      {answer.limitation_texts.length > 0 ? (
        <section aria-label="Limitations of the data">
          <h3>Limitations of the data</h3>
          <ul>
            {answer.limitation_texts.map((text) => (
              <li key={text}>{text}</li>
            ))}
          </ul>
        </section>
      ) : null}
      {answer.provenance_note ? <p className="muted">{answer.provenance_note}</p> : null}
    </div>
  );
}
