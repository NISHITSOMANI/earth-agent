import type { TurnResult } from "../lib/api";
import { Notice } from "./ui";

export function RefusalView({ result }: { result: TurnResult; onAsk?: (q: string) => void }) {
  return (
    <Notice tone="stop">
      <p>
        <strong>This question can't be answered.</strong> {result.message}
      </p>
      {result.suggested_alternative ? <p>Try instead: {result.suggested_alternative}</p> : null}
    </Notice>
  );
}
