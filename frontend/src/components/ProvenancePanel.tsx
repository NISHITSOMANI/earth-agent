/**
 * Provenance panel (P4-09): every U2 field, a citation to copy, and the
 * notebook that reproduces the number.
 *
 * U2 requires: dataset short name, version, DOI, run type (provisional or
 * final), date range, data cut-off date, method, a BibTeX/APA citation and a
 * notebook that reproduces the number. All of it comes from the server's
 * ProvenanceCard (engine/provenance.py) unchanged.
 */
import { useState, type ReactNode } from "react";

import type { Provenance } from "../lib/api";
import { Badge, Button } from "./ui";

function runBadge(provenance: Provenance) {
  const provisional = provenance.quality_tier.toLowerCase().includes("provisional") || provenance.run.toLowerCase() === "late";
  return (
    <Badge tone={provisional ? "warn" : "ok"}>
      {provisional ? "Provisional" : "Final"} · {provenance.run} run
    </Badge>
  );
}

async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}

function CopyButton({ label, text }: { label: string; text: string }) {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");
  return (
    <Button
      variant="secondary"
      onClick={async () => {
        setState((await copyText(text)) ? "copied" : "failed");
        window.setTimeout(() => setState("idle"), 2500);
      }}
    >
      {state === "copied" ? "Copied" : state === "failed" ? "Copy failed - select the text below" : label}
      <span className="visually-hidden" role="status">
        {state === "copied" ? `${label}: copied to the clipboard` : ""}
      </span>
    </Button>
  );
}

export function ProvenancePanel({
  provenance,
  notebookUrls,
}: {
  provenance: Provenance;
  notebookUrls: { ipynb: string; py: string } | null;
}) {
  const rows: [string, ReactNode][] = [
    ["Dataset", <>
      <strong>{provenance.short_name}</strong> - {provenance.title}
    </>],
    ["Version", provenance.collection_version],
    [
      "DOI",
      <a href={`https://doi.org/${provenance.doi}`} target="_blank" rel="noreferrer">
        {provenance.doi}
      </a>,
    ],
    ["Run", runBadge(provenance)],
    ["Period answered", provenance.period_label],
    [
      "Data cut-off",
      provenance.data_cutoff ? (
        <>
          {provenance.data_cutoff} <span className="muted">(newest day in the store, from {provenance.data_cutoff_source})</span>
        </>
      ) : (
        <span className="muted">unknown ({provenance.data_cutoff_source})</span>
      ),
    ],
    ["Method", provenance.method],
    ["District boundaries", provenance.boundary_vintage ?? "not applicable"],
    ["Processing versions read", provenance.version_tokens.join(", ") || "none recorded"],
  ];

  return (
    <section className="provenance" aria-labelledby="provenance-title">
      <h3 id="provenance-title">Where this number comes from</h3>
      <table className="table provenance-table">
        <tbody>
          {rows.map(([label, value]) => (
            <tr key={label}>
              <th scope="row">{label}</th>
              <td>{value}</td>
            </tr>
          ))}
        </tbody>
      </table>

      <h3>Cite this data</h3>
      <p className="citation-apa">{provenance.apa}</p>
      <div className="row">
        <CopyButton label="Copy APA citation" text={provenance.apa} />
        <CopyButton label="Copy BibTeX" text={provenance.bibtex} />
      </div>
      <details>
        <summary>Show BibTeX</summary>
        <pre className="bibtex">{provenance.bibtex}</pre>
      </details>

      <h3>Reproduce it</h3>
      {notebookUrls ? (
        <>
          <p className="muted">
            A notebook that re-runs this exact computation with the same code and checks it against the number shown
            here. It needs a copy of the derived data store to run.
          </p>
          <div className="row">
            <a className="btn btn-secondary" href={notebookUrls.ipynb} download>
              Download notebook (.ipynb)
            </a>
            <a className="btn btn-secondary" href={notebookUrls.py} download>
              Download script (.py)
            </a>
          </div>
        </>
      ) : (
        <p className="muted">The reproduction notebook is available once the answer has been saved.</p>
      )}
    </section>
  );
}
