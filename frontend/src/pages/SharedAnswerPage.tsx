import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { AnswerView } from "../components/AnswerView";
import { Card, Notice, Spinner } from "../components/ui";
import { api, ApiError, type SharedAnswer } from "../lib/api";

function formatDate(iso: string): string {
  return new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });
}

/** "How to cite this answer": the page itself, plus the dataset it rests on. */
export function citationFor(shared: SharedAnswer, url: string): string {
  const provenance = shared.result.answer?.provenance;
  const year = shared.created_at.slice(0, 4);
  const data = provenance ? ` Data: ${provenance.short_name} v${provenance.collection_version}, doi:${provenance.doi}.` : "";
  return `earth-agent (${year}). Answer to "${shared.question}" (asked ${formatDate(shared.created_at)}).${data} ${url}`;
}

/** P4-11: a shared answer, read-only, with its full provenance and a citation footer. */
export function SharedAnswerPage() {
  const { slug = "" } = useParams();
  const [shared, setShared] = useState<SharedAnswer | null>(null);
  const [error, setError] = useState<ApiError | null>(null);

  useEffect(() => {
    api
      .shared(slug)
      .then(setShared)
      .catch((caught) => setError(caught instanceof ApiError ? caught : new ApiError(0, "unknown", "could not load")));
  }, [slug]);

  if (error) {
    return (
      <Notice tone="warn" role="alert">
        <p>{error.status === 404 ? "This link doesn't point to a shared answer. It may have been unshared." : error.message}</p>
        <p>
          <Link to="/">Ask your own question</Link>
        </p>
      </Notice>
    );
  }
  if (!shared) return <Spinner label="Loading the shared answer…" />;

  const answer = shared.result.answer;
  const url = `${window.location.origin}/a/${slug}`;
  return (
    <article>
      <p className="breadcrumb">
        <span className="eyebrow-pill eyebrow">Shared answer</span>
        <span>Asked {formatDate(shared.created_at)} · read-only</span>
      </p>
      <h1 className="answer-title">{shared.question}</h1>
      <Card>
        {answer ? (
          <AnswerView
            answer={answer}
            answerId={null}
            notebookUrls={{ ipynb: api.sharedNotebookUrl(slug, "ipynb"), py: api.sharedNotebookUrl(slug, "py") }}
          />
        ) : (
          <p>{shared.result.message}</p>
        )}
      </Card>
      <footer className="card citation-footer" aria-label="How to cite this answer">
        <h2>How to cite this answer</h2>
        <p className="citation-apa">{citationFor(shared, url)}</p>
        {answer?.provenance ? (
          <p className="muted">
            Please also cite the dataset itself: {answer.provenance.apa}
          </p>
        ) : null}
        <p className="muted">
          This is the answer as it was given on {formatDate(shared.created_at)}, from the data then available
          {answer?.provenance?.data_cutoff ? ` (cut-off ${answer.provenance.data_cutoff})` : ""}. Satellite data is
          sometimes revised; the notebook re-runs the computation and says whether it still matches.
        </p>
      </footer>
    </article>
  );
}
