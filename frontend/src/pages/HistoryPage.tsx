import { useEffect, useState } from "react";
import { Link, Navigate } from "react-router-dom";

import { Badge, Notice, Spinner } from "../components/ui";
import { api, ApiError, type AnswerSummary } from "../lib/api";
import { useAuth } from "../lib/auth";

const STATUS: Record<string, { tone: "ok" | "warn" | "stop" | "info"; text: string }> = {
  answered: { tone: "ok", text: "Answered" },
  refused: { tone: "stop", text: "Refused" },
  cannot_answer: { tone: "warn", text: "No number" },
  needs_clarification: { tone: "info", text: "Asked which place" },
};

export function HistoryPage() {
  const { user, loading } = useAuth();
  const [items, setItems] = useState<AnswerSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!user) return;
    api
      .answers()
      .then((data) => setItems(data.answers))
      .catch((caught) => setError(caught instanceof ApiError ? caught.message : "could not load your history"));
  }, [user]);

  if (loading) return <Spinner label="Loading…" />;
  if (!user) return <Navigate to="/login" state={{ from: "/history" }} replace />;

  return (
    <section>
      <h1>Your answers</h1>
      {error ? (
        <Notice tone="stop" role="alert">
          {error}
        </Notice>
      ) : null}
      {items === null && !error ? <Spinner label="Loading…" /> : null}
      {items?.length === 0 ? (
        <p>
          Nothing yet. <Link to="/">Ask a question</Link>.
        </p>
      ) : null}
      <ul className="history">
        {items?.map((item) => {
          const status = STATUS[item.status] ?? { tone: "info" as const, text: item.status };
          return (
            <li key={item.id} className="card">
              <div className="row">
                <Badge tone={status.tone}>{status.text}</Badge>
                <span className="muted">{new Date(item.created_at).toLocaleString()}</span>
                {item.shared ? <Badge tone="info">Shared</Badge> : null}
              </div>
              <p>
                <Link to={`/answers/${encodeURIComponent(item.id)}`}>{item.question}</Link>
              </p>
              <p className="muted">{item.headline}</p>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
