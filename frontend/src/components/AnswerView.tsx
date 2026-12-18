import { api, type Answer } from "../lib/api";
import { AnomalyChart, SeriesChart, unitLabel } from "./Charts";
import { ProvenancePanel } from "./ProvenancePanel";
import { ReportView } from "./ReportView";
import { ResultTable } from "./ResultTable";
import { Badge } from "./ui";

const CONFIDENCE_TONE: Record<string, "ok" | "warn" | "stop"> = { high: "ok", medium: "warn", low: "stop" };

function asNumber(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

const VARIABLE_NAMES: Record<string, string> = {
  precipitation: "rainfall",
  temperature_mean: "mean temperature",
  temperature_max: "maximum temperature",
  temperature_min: "minimum temperature",
};

/** The daily values behind the chart, as a table - the chart's accessible twin. */
function DailyTable({ answer, units }: { answer: Answer; units: string }) {
  if (answer.chart_data.length === 0) return null;
  return (
    <details>
      <summary>Show the {answer.chart_data.length} daily values as a table</summary>
      <div className="data-table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th scope="col">Date (UTC day)</th>
              <th scope="col" className="num">
                Value ({unitLabel(units)})
              </th>
            </tr>
          </thead>
          <tbody>
            {answer.chart_data.map((point) => (
              <tr key={point.date}>
                <td>{point.date}</td>
                <td className="num">{point.value === null ? "no data" : point.value}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}

/**
 * A composed answer, rendered as given. ``prose`` is shown verbatim: it has
 * passed the number guard on the server (ADR 0026), and rewording it here
 * would put text in front of the user that the guard never checked.
 */
export function AnswerView({
  answer,
  answerId,
  notebookUrls,
}: {
  answer: Answer;
  answerId: string | null;
  /** Override where the notebook downloads come from (a shared answer, P4-11). */
  notebookUrls?: { ipynb: string; py: string } | null;
}) {
  const downloads =
    notebookUrls !== undefined
      ? notebookUrls
      : answerId
        ? { ipynb: api.notebookUrl(answerId, "ipynb"), py: api.notebookUrl(answerId, "py") }
        : null;
  const provenance = answer.provenance;
  // What the chart data is comes from the composer (chart_meta), never from
  // the provenance card, whose units are the headline's (percent, for an anomaly).
  const variable = answer.chart_meta.variable ?? "";
  const units = answer.chart_meta.units ?? "";
  const place = answer.map_data.label ?? "this region";
  const period = answer.chart_meta.period_label ?? "";
  const variableName = answer.chart_meta.variable_label ?? VARIABLE_NAMES[variable] ?? variable;
  const anomalyValue = asNumber(answer.facts["anomaly.value"]);
  const anomalyNormal = asNumber(answer.facts["anomaly.normal"]);

  return (
    <div className="answer stack">
      {answer.report ? <ReportView report={answer.report} /> : null}
      {answer.report ? <h3>The computed answer</h3> : null}
      <p className="answer-prose">{answer.prose}</p>
      <div className="row">
        <Badge tone={CONFIDENCE_TONE[answer.confidence] ?? "info"}>Confidence: {answer.confidence}</Badge>
        {provenance ? <Badge tone="info">{provenance.citable}</Badge> : null}
      </div>

      {anomalyValue !== null && anomalyNormal !== null && Object.keys(answer.baseline_values).length > 0 ? (
        <AnomalyChart
          title={`${place}: this period against each baseline year`}
          baselineValues={answer.baseline_values}
          value={anomalyValue}
          normal={anomalyNormal}
          units={units}
          periodLabel={period || "This period"}
        />
      ) : null}
      {answer.chart_data.length > 0 ? (
        <SeriesChart
          title={`Daily ${variableName}, ${place}${period ? ` (${period})` : ""}`}
          points={answer.chart_data}
          units={units}
          kind={variable === "precipitation" ? "bars" : "line"}
        />
      ) : null}
      {answer.compare_chart_data && answer.compare_chart_data.length > 0 ? (
        <SeriesChart
          title={`Daily ${variableName}, ${place} (${answer.chart_meta.compare_period_label ?? "compared period"})`}
          points={answer.compare_chart_data}
          units={units}
          kind={variable === "precipitation" ? "bars" : "line"}
        />
      ) : null}
      <DailyTable answer={answer} units={units} />
      <ResultTable answer={answer} />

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
      {provenance ? (
        <ProvenancePanel provenance={provenance} notebookUrls={downloads} />
      ) : (
        <p className="muted">{answer.provenance_note}</p>
      )}
    </div>
  );
}
