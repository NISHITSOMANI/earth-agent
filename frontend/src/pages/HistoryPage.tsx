import { useEffect, useMemo, useState } from "react";
import { Link, Navigate } from "react-router-dom";

import { IconArrowRight, IconFilter, IconHistory, IconSearch } from "../components/icons";
import { Badge, ButtonLink, EmptyState, Notice, PageHeader, Select, Spinner, type SelectOption } from "../components/ui";
import { api, ApiError, type AnswerSummary } from "../lib/api";
import { useAuth } from "../lib/auth";

const STATUS: Record<string, { tone: "ok" | "warn" | "stop" | "info"; text: string }> = {
  answered: { tone: "ok", text: "Answered" },
  refused: { tone: "stop", text: "Refused" },
  cannot_answer: { tone: "warn", text: "No number" },
  needs_clarification: { tone: "info", text: "Asked which place" },
};

type Filter = "all" | "answered" | "refused" | "cannot_answer" | "needs_clarification";

const FILTERS: SelectOption<Filter>[] = [
  { value: "all", label: "All answers" },
  { value: "answered", label: "Answered" },
  { value: "refused", label: "Refused" },
  { value: "cannot_answer", label: "No number" },
  { value: "needs_clarification", label: "Asked which place" },
];

function when(iso: string): string {
  return new Date(iso).toLocaleString(undefined, { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
}

export function HistoryPage() {
  const { user, loading } = useAuth();
  const [items, setItems] = useState<AnswerSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<Filter>("all");
  const [search, setSearch] = useState("");

  useEffect(() => {
    if (!user) return;
    api
      .answers()
      .then((data) => setItems(data.answers))
      .catch((caught) => setError(caught instanceof ApiError ? caught.message : "could not load your history"));
  }, [user]);

  const shown = useMemo(() => {
    const needle = search.trim().toLowerCase();
    return (items ?? []).filter(
      (item) =>
        (filter === "all" || item.status === filter) &&
        (!needle || item.question.toLowerCase().includes(needle) || item.headline.toLowerCase().includes(needle)),
    );
  }, [items, filter, search]);

  if (loading) return <Spinner label="Loading…" />;
  if (!user) return <Navigate to="/login" state={{ from: "/history" }} replace />;

  return (
    <section className="history-page">
      <PageHeader
        title="Your answers"
        description="Every question you've asked, with what we answered. Open one to see its charts, sources and notebook."
        actions={<ButtonLink to="/">Ask a question</ButtonLink>}
      />
      {error ? (
        <Notice tone="stop" role="alert">
          {error}
        </Notice>
      ) : null}
      {items === null && !error ? <Spinner label="Loading…" /> : null}
      {items?.length === 0 ? (
        <EmptyState icon={<IconHistory size={28} />} title="Nothing yet">
          <p className="muted">Questions you ask will appear here.</p>
          <ButtonLink to="/">Ask a question</ButtonLink>
        </EmptyState>
      ) : null}
      {items && items.length > 0 ? (
        <>
          <div className="toolbar">
            <label className="search">
              <IconSearch size={18} />
              <span className="visually-hidden">Search your answers</span>
              <input
                type="search"
                className="search-input"
                placeholder="Search questions"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
              />
            </label>
            <Select label="Show" value={filter} options={FILTERS} onChange={setFilter} icon={<IconFilter size={16} />} />
          </div>
          <p className="muted result-count">
            {shown.length} of {items.length} {items.length === 1 ? "answer" : "answers"}
          </p>
          <ul className="history">
            {shown.map((item) => {
              const status = STATUS[item.status] ?? { tone: "info" as const, text: item.status };
              return (
                <li key={item.id}>
                  <Link to={`/answers/${encodeURIComponent(item.id)}`} className="history-item">
                    <div className="history-item-top">
                      <Badge tone={status.tone}>{status.text}</Badge>
                      {item.shared ? <Badge tone="info">Shared</Badge> : null}
                      <span className="history-date">{when(item.created_at)}</span>
                    </div>
                    <p className="history-question">{item.question}</p>
                    {item.headline ? <p className="history-headline">{item.headline}</p> : null}
                    <span className="history-open">
                      Open <IconArrowRight size={16} />
                    </span>
                  </Link>
                </li>
              );
            })}
          </ul>
          {shown.length === 0 ? <p className="muted">No answers match.</p> : null}
        </>
      ) : null}
    </section>
  );
}
