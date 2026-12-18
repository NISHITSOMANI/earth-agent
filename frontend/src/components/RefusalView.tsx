/**
 * Refusal UX (P4-10): the reason, in plain words, plus what to ask instead.
 *
 * Three layers, each from a different source:
 * 1. A short title and a one-paragraph "why" per refusal rule, written here,
 *    for a reader who has never heard of a grid cell or a Late run.
 * 2. The server's own message and suggested alternative (refuse.py), which
 *    are specific to *this* question - the place, the date, the product - and
 *    are shown verbatim, never paraphrased.
 * 3. Example questions that are known to answer (lib/examples.ts), one click
 *    away, so a refusal is never a dead end.
 *
 * An unknown reason code still renders, with a generic title and the
 * server's message intact: a new rule must never produce a blank refusal.
 */
import type { TurnResult } from "../lib/api";
import { ANSWERABLE_EXAMPLES } from "../lib/examples";
import { Button, Notice } from "./ui";

interface Rule {
  title: string;
  why: string;
}

const RULES: Record<string, Rule> = {
  variable_out_of_scope: {
    title: "That isn't something this tool measures",
    why: "earth-agent answers questions about rainfall and air temperature only, from two NASA datasets it can cite exactly. Air quality, soil moisture, wind and other variables are outside what it can stand behind.",
  },
  variable_not_found: {
    title: "We couldn't find rainfall or temperature in your question",
    why: "earth-agent answers questions about rainfall and air temperature. Words are matched exactly, so a misspelling isn't recognised - and we never guess which one you meant, because a guess would answer a question you didn't ask.",
  },
  sub_grid_scale: {
    title: "That is smaller than the data can see",
    why: "The satellite rainfall data comes in cells about 11 km across (temperature cells are about 55 km). A farm, a village or a single coordinate sits inside one cell, so any number for it would be the cell's average presented as if it were local. The honest unit is the district.",
  },
  future_date: {
    title: "That hasn't happened yet",
    why: "This tool reports what satellites and reanalysis measured. It does not forecast.",
  },
  period_not_complete: {
    title: "That period isn't over yet",
    why: "The period you asked about is still running, or its last days have not been published. A figure for the days so far is not a figure for the whole period, so we don't show one under the whole period's name - but you can ask for the days so far.",
  },
  comparison_not_understood: {
    title: "We couldn't tell what to compare with",
    why: "Your question compares with something, but we could only read part of it. We can compare two periods (a year, a month and year, or a season and year) or compare with the normal. Answering without the comparison would answer a different question, so we don't.",
  },
  latency_unavailable: {
    title: "That data isn't published yet",
    why: "NASA publishes each day's data after a delay - about a day for rainfall, and about two weeks for temperature. The period you asked about has happened, but its data has not arrived yet.",
  },
  before_record_start: {
    title: "That is before the data begins",
    why: "Each dataset starts on a fixed date (satellite rainfall in 1998, temperature reanalysis in 1980). There is no measurement to report before then.",
  },
  after_record_end: {
    title: "That is after this dataset ends",
    why: "The dataset you asked about stops before the period you named.",
  },
  run_unavailable_for_period: {
    title: "That version of the data doesn't cover this period",
    why: "NASA's research-grade, gauge-calibrated rainfall (the Final run) stopped being produced in September 2025. This tool answers from the near-real-time Late run instead, and labels it as such, rather than silently swapping one for the other.",
  },
  run_policy_unsupported: {
    title: "That data version can't be requested by name",
    why: "Answers use the near-real-time Late run and say so on every answer. Asking for a specific run is not supported yet.",
  },
  boundary_changed: {
    title: "That district's boundary has changed",
    why: "Districts are created, split and redrawn. If our boundary for a district no longer matches the one in force, a number for it would describe a different area from the one you mean - so we decline rather than answer for the wrong place.",
  },
  state_incomplete: {
    title: "That state can't be answered as a whole yet",
    why: "A state is answered only when every district inside it can be. At least one of this state's districts has a changed or missing boundary.",
  },
  region_not_found: {
    title: "We couldn't find that place",
    why: "Place names are matched exactly against India's official district and state list - we never guess at a near match, because a guess would answer for the wrong place.",
  },
  date_not_found: {
    title: "We couldn't tell which period you meant",
    why: "Name a year, a month and year, a season (like 'the 2023 monsoon') or a date range.",
  },
  clarification_invalid_choice: {
    title: "That choice wasn't one of the options",
    why: "Ask the question again and pick one of the places offered.",
  },
};

const SPEC_RULE: Rule = {
  title: "The question needs adjusting",
  why: "The question asks for something the calculation can't do as phrased - for example a comparison window that is too short or overlaps the period being judged.",
};

const FALLBACK: Rule = {
  title: "This question can't be answered",
  why: "It falls outside what this tool can answer with a number it can stand behind.",
};

export function ruleFor(code: string): Rule {
  if (RULES[code]) return RULES[code]!;
  if (/^(baseline_|anomaly_|period_|operation_|state_on_state|run_not_offered)/.test(code)) return SPEC_RULE;
  return FALLBACK;
}

export function RefusalView({ result, onAsk }: { result: TurnResult; onAsk?: (q: string) => void }) {
  const rule = ruleFor(result.reason_code);
  const examples = ANSWERABLE_EXAMPLES.slice(0, 3);
  return (
    <div className="refusal stack">
      <Notice tone="stop">
        <p>
          <strong>{rule.title}.</strong> {rule.why}
        </p>
        <p className="refusal-detail">{result.message}</p>
      </Notice>
      {result.suggested_alternative ? (
        <p>
          <strong>Try instead:</strong> {result.suggested_alternative}
        </p>
      ) : null}
      {result.suggested_question && onAsk ? (
        <p>
          <Button onClick={() => onAsk(result.suggested_question as string)}>
            Ask: “{result.suggested_question}”
          </Button>
        </p>
      ) : null}
      {onAsk ? (
        <div>
          <p className="muted">Or ask one of these, which this tool can answer:</p>
          <ul className="examples">
            {examples.map((example) => (
              <li key={example}>
                <Button variant="link" onClick={() => onAsk(example)}>
                  {example}
                </Button>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      <p className="muted refusal-code">Refusal reason: {result.reason_code}. Refusals never count against your monthly answers.</p>
    </div>
  );
}
