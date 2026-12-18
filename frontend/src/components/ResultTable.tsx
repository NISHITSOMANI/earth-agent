/**
 * P4-07, as cut (IMPLEMENTATION-PLAN.md §8 item 4, chosen by the owner on
 * 2026-12-18): the district result as a table, beside the chart, instead of a
 * shaded map.
 *
 * Why no map: ADR 0012 found that publishing a map of India is the regulated
 * act (DST Guidelines clause 8(xiii)), and that our boundary layer
 * (LGD_Districts) cannot back a published map until Survey of India answers in
 * writing. Statistics keyed to district names are not a map and ship freely.
 * The deployed app carries no boundary geometry at all, so there is nothing
 * here that could draw one by accident.
 *
 * Every figure in the table is a fact the composer recorded (Answer.facts),
 * shown exactly as recorded - the same values the number guard traced in the
 * prose above it.
 */
import type { Answer } from "../lib/api";
import { unitLabel } from "./Charts";

const FACT_LABELS: [string, string][] = [
  ["value", "Result"],
  ["when", "On"],
  ["anomaly.value", "This period"],
  ["anomaly.normal", "Normal (baseline mean)"],
  ["anomaly.absolute_abs", "Difference from normal"],
  ["anomaly.percent", "Departure from normal (%)"],
  ["anomaly.percentile", "Percentile among baseline years"],
  ["anomaly.n_years", "Baseline years"],
  ["coverage.n_days_with_data", "Days with data"],
  ["coverage.n_days", "Days in period"],
  // ADR 0039: a comparison of two periods.
  ["compare.value", "Compared period"],
  ["compare.when", "On (compared period)"],
  ["compare.difference_abs", "Difference"],
  ["compare.percent_abs", "Difference (%)"],
];

const UNITLESS = new Set([
  "when",
  "anomaly.percent",
  "anomaly.percentile",
  "anomaly.n_years",
  "coverage.n_days_with_data",
  "coverage.n_days",
  "compare.when",
  "compare.percent_abs",
]);

export function ResultTable({ answer }: { answer: Answer }) {
  const map = answer.map_data;
  const units = unitLabel(answer.chart_meta.units ?? "");
  const districts = map.district_ids?.length ?? 0;
  const facts = FACT_LABELS.filter(([key]) => answer.facts[key] !== undefined);

  return (
    <section aria-labelledby="result-table-title">
      <h3 id="result-table-title">Result</h3>
      <table className="table result-table">
        <tbody>
          <tr>
            <th scope="row">Region</th>
            <td>{map.label ?? "unknown"}</td>
          </tr>
          <tr>
            <th scope="row">Type</th>
            <td>
              {map.region_type === "state"
                ? `State - the area-weighted mean of its ${districts} districts`
                : map.region_type === "district"
                  ? "District"
                  : (map.region_type ?? "unknown")}
            </td>
          </tr>
          {map.state && map.region_type !== "state" ? (
            <tr>
              <th scope="row">State</th>
              <td>{map.state}</td>
            </tr>
          ) : null}
          {answer.chart_meta.period_label ? (
            <tr>
              <th scope="row">Period (UTC days)</th>
              <td>{answer.chart_meta.period_label}</td>
            </tr>
          ) : null}
          {answer.chart_meta.compare_period_label ? (
            <tr>
              <th scope="row">Compared with (UTC days)</th>
              <td>{answer.chart_meta.compare_period_label}</td>
            </tr>
          ) : null}
          {facts.map(([key, label]) => (
            <tr key={key}>
              <th scope="row">{label}</th>
              <td className="num-left">
                {String(answer.facts[key])}
                {UNITLESS.has(key) || !units ? "" : ` ${units}`}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="muted map-note">
        No map is shown. District boundaries for a published map of India must come from a source cleared for it;
        ours is awaiting that clearance, so results are given as numbers keyed to the district's name.
      </p>
    </section>
  );
}
