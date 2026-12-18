import type { Report } from "../lib/api";

/**
 * The AI-written report (ADR 0038), shown above the computed answer.
 *
 * Rendered verbatim, like the answer's prose: every number in it was put
 * there by the server and checked by the number guard, so rewording it here
 * would show text the guard never saw. The figures table is the app's own,
 * not the model's - it is what the report's sentences can be checked against.
 */
export function ReportView({ report }: { report: Report }) {
  return (
    <section className="report stack" aria-label="Report">
      <p className="report-headline">{report.headline}</p>
      {report.key_points.length > 0 ? (
        <ul className="report-points">
          {report.key_points.map((point) => (
            <li key={point}>{point}</li>
          ))}
        </ul>
      ) : null}
      {report.summary ? <p>{report.summary}</p> : null}

      <table className="table report-figures">
        <caption>The figures behind this report</caption>
        <tbody>
          {report.figures.map((figure) => (
            <tr key={figure.label}>
              <th scope="row">{figure.label}</th>
              <td>{figure.value}</td>
            </tr>
          ))}
        </tbody>
      </table>

      {report.unavailable.length > 0 ? (
        <div>
          <p className="muted">Asked for, but could not be computed:</p>
          <ul>
            {report.unavailable.map((item) => (
              <li key={item.label}>
                <strong>{item.label}</strong>: {item.reason}
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      <p className="muted report-note">
        Written by a local AI model ({report.model}), which chose what to include and wrote the wording. It never saw
        the values: the app filled in every number and date from the computed results and checked each one.
        {report.headline_by === "app" ? " The headline is the app's own." : ""}
        {report.sentences_dropped > 0
          ? ` ${report.sentences_dropped} sentence${report.sentences_dropped === 1 ? "" : "s"} it wrote ${
              report.sentences_dropped === 1 ? "was" : "were"
            } removed for failing a check.`
          : ""}
      </p>
    </section>
  );
}
