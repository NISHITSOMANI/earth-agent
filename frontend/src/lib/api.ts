/**
 * Typed client for the earth-agent API (ADR 0031).
 *
 * The web app renders what the API returns and computes nothing of its own:
 * prose, facts, chart points and provenance all arrive already composed and
 * number-guarded on the server (ADR 0010). Nothing in this file, or anywhere
 * in the app, derives a new number from them - charts plot the points given,
 * tables list them as given.
 */

export type JobStatus = "queued" | "running" | "needs_clarification" | "done" | "failed";
export type StepState = "pending" | "running" | "waiting" | "done" | "skipped";
export type TurnStatus = "answered" | "refused" | "cannot_answer" | "needs_clarification";

export interface Step {
  name: string;
  label: string;
  state: StepState;
  started_at: string | null;
  finished_at: string | null;
  duration_ms: number | null;
}

export interface ChartPoint {
  date: string;
  value: number | null;
}

export interface Provenance {
  short_name: string;
  title: string;
  collection_version: string;
  doi: string;
  run: string;
  quality_tier: string;
  variable: string;
  native_units: string;
  display_units: string;
  period_label: string;
  data_cutoff: string | null;
  data_cutoff_source: string;
  method: string;
  boundary_vintage: string | null;
  version_tokens: string[];
  limitation_codes: string[];
  bibtex: string;
  apa: string;
  citable: string;
}

export interface MapData {
  region_type?: string;
  label?: string;
  state?: string | null;
  district_ids?: string[];
}

export interface Answer {
  prose: string;
  confidence: string;
  facts: Record<string, unknown>;
  caveats: string[];
  limitation_texts: string[];
  chart_data: ChartPoint[];
  baseline_chart_data: Record<string, ChartPoint[]>;
  /** Each baseline year's aggregate, as the engine computed it (P4-08). */
  baseline_values: Record<string, number | null>;
  /** What the chart data is: variable, its units, and the period (P4-08). */
  chart_meta: {
    variable?: string;
    variable_label?: string;
    units?: string;
    period_label?: string;
    compare_period_label?: string;
  };
  map_data: MapData;
  provenance: Provenance | null;
  provenance_note: string | null;
  /** ADR 0038: the AI-written report around the answer, when a local model is configured. */
  report?: Report | null;
  /** ADR 0039: the compared period's daily series, for a two-period comparison. */
  compare_chart_data?: ChartPoint[];
}

/**
 * Written by a local language model from placeholders; every number and date
 * in it was filled in by the server from computed results and passed the
 * number guard (ADR 0038). Absent when no model is configured or no report
 * passed the checks.
 */
export interface Report {
  model: string;
  headline: string;
  /** "app" when every headline the model wrote failed a check. */
  headline_by: "ai" | "app";
  key_points: string[];
  summary: string;
  figures: { label: string; value: string }[];
  unavailable: { label: string; reason: string }[];
  analyses: string[];
  planned_by: string;
  sentences_dropped: number;
}

export interface ClarificationOption {
  index: number;
  label: string;
  name: string;
  type: string;
  state: string | null;
}

export interface TurnResult {
  status: TurnStatus;
  reason_code: string;
  message: string;
  suggested_alternative: string | null;
  clarification: {
    /** "region": which place; "rewrite": confirm the AI's rewording (ADR 0037). */
    kind?: "region" | "rewrite";
    question: string;
    options: ClarificationOption[];
    rewritten_question?: string;
  } | null;
  answer: Answer | null;
  spec: Record<string, unknown> | null;
  caveat_codes: string[];
  /** The confirmed rewording this turn was answered from, if any (ADR 0037). */
  rewritten_question?: string | null;
  /** ADR 0039: a question offered in place of a refused one, ready to ask as written. */
  suggested_question?: string | null;
}

export interface Job {
  id: string;
  status: JobStatus;
  question: string;
  today: string;
  turns: number;
  steps: Step[];
  result: TurnResult | null;
  error: { code: string; message: string } | null;
  created_at: string;
  updated_at: string;
  poll_after_ms: number | null;
  answer_id?: string | null;
  quota?: Quota | null;
}

/** The monthly answer allowance. Unlimited by default (ADR 0044): then there is no limit or count left. */
export interface Quota {
  unlimited?: boolean;
  limit: number | null;
  used: number;
  remaining: number | null;
  resets_at: string;
}

export interface User {
  id: string;
  email: string;
  plan: string;
  created_at: string;
}

export interface Health {
  status: string;
  version: string;
  environment: string;
  job_execution: string;
  started_at: string;
  uptime_s: number;
  store_present: boolean;
}

export interface ProductFreshness {
  product: string;
  status: "current" | "complete" | "lagging" | "stale" | "unknown";
  message: string;
  latest_day?: string | null;
  expected_latest_day?: string | null;
  lag_days?: number | null;
  checked_at?: string;
  days_held?: number;
  gaps?: number;
}

export interface ServiceStatus extends Health {
  data: ProductFreshness[];
}

export interface AnswerSummary {
  id: string;
  job_id: string;
  question: string;
  status: TurnStatus;
  reason_code: string;
  headline: string;
  created_at: string;
  shared: boolean;
}

export interface StoredAnswer {
  id: string;
  job_id: string;
  question: string;
  today: string;
  status: TurnStatus;
  result: TurnResult;
  versions: Record<string, unknown>;
  timings: Record<string, unknown>;
  created_at: string;
  share_slug: string | null;
}

/** A shared answer as anyone with the link sees it: no owner, no job id (P4-11). */
export interface SharedAnswer {
  question: string;
  today: string;
  status: TurnStatus;
  result: TurnResult;
  versions: Record<string, unknown>;
  created_at: string;
  share_slug: string;
}

/** An API failure, carrying the server's stable error code (ADR 0031). */
// --- the explorer (ADR 0043) --------------------------------------------------------

export type ExploreKind = "month" | "monsoon";
export type CellStatus = "ok" | "refused" | "no_number";

export interface ExploreVariable {
  value: string;
  label: string;
  first_year: number;
  latest_day: string;
  last_month: { year: number; month: number };
  last_monsoon: number;
  normal: string;
}

export interface ExploreOptions {
  variables: ExploreVariable[];
  kinds: ExploreKind[];
  today: string;
}

export interface ExploreProvenance {
  short_name?: string;
  title?: string;
  collection_version?: string;
  doi?: string;
  run?: string;
  citable?: string;
  data_cutoff?: string | null;
  boundary_vintage?: string | null;
  method?: string;
}

/** One district on the map: its composed answer's figures, or why there are none. */
export interface MapCell {
  district_id: string;
  name: string;
  state: string;
  status: CellStatus;
  code: string;
  reason: string;
  value: number | null;
  normal: number | null;
  departure: number | null;
  percentile: number | null;
  confidence: string;
  prose: string;
}

export interface MapLayer {
  variable: string;
  variable_label: string;
  kind: ExploreKind;
  period: { start: string; end: string; label: string };
  units: string;
  departure_units: string;
  baseline: { label: string; kind: string; first_year: number; last_year: number };
  counts: { ok: number; refused: number; no_number: number };
  districts: MapCell[];
  provenance: ExploreProvenance;
  computed_on: string;
  seconds: number;
}

export interface DistrictName {
  district_id: string;
  name: string;
  state: string;
  answerable: boolean;
}

export interface ProfileMonth {
  label: string;
  month: number;
  start: string;
  end: string;
  status: CellStatus;
  code: string;
  reason: string;
  value: number | null;
  normal: number | null;
  departure: number | null;
  percentile: number | null;
  baseline_label: string;
  prose: string;
}

export interface ProfileYear {
  year: number;
  status: CellStatus;
  code: string;
  reason: string;
  value: number | null;
}

export interface ProfileSection {
  variable: string;
  variable_label: string;
  units: string;
  departure_units: string;
  baseline_label: string;
  months: ProfileMonth[];
  years: ProfileYear[];
  highest_year: number | null;
  lowest_year: number | null;
  provenance: ExploreProvenance;
}

export interface DistrictPage {
  district: {
    district_id: string;
    name: string;
    state: string;
    answerable: boolean;
    status: string;
    status_reason: string;
    caveats: string[];
    lgd_code: number;
    same_name_elsewhere: string[];
  };
  refusal: { code: string; message: string } | null;
  sections: ProfileSection[];
  questions: string[];
  boundary_vintage: Record<string, unknown>;
}

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly requestId: string | null = null,
    readonly detail: unknown = null,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

async function request<T>(method: string, path: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, {
      method,
      credentials: "same-origin",
      headers: body === undefined ? {} : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError(0, "network_error", "could not reach the server - check your connection");
  }
  if (response.status === 204) return undefined as T;
  let payload: unknown = null;
  try {
    payload = await response.json();
  } catch {
    // A non-JSON body (e.g. a host's own gateway error page) - handled below.
  }
  if (!response.ok) {
    const error = (payload as { error?: { code?: string; message?: string; request_id?: string; detail?: unknown } } | null)?.error;
    throw new ApiError(
      response.status,
      error?.code ?? `http_${response.status}`,
      error?.message ?? `the server answered ${response.status}`,
      error?.request_id ?? response.headers.get("X-Request-ID"),
      error?.detail ?? null,
    );
  }
  return payload as T;
}

export const api = {
  health: (signal?: AbortSignal) => request<Health>("GET", "/api/health", undefined, signal),
  status: () => request<ServiceStatus>("GET", "/api/status"),
  me: () => request<{ user: User; quota?: Quota }>("GET", "/api/auth/me"),
  signup: (email: string, password: string) =>
    request<{ user: User }>("POST", "/api/auth/signup", { email, password }),
  login: (email: string, password: string) =>
    request<{ user: User }>("POST", "/api/auth/login", { email, password }),
  logout: () => request<void>("POST", "/api/auth/logout"),
  submit: (question: string, clientRequestId?: string) =>
    request<Job>("POST", "/api/jobs", { question, client_request_id: clientRequestId }),
  job: (id: string, signal?: AbortSignal) =>
    request<Job>("GET", `/api/jobs/${encodeURIComponent(id)}`, undefined, signal),
  clarify: (id: string, choice: number) =>
    request<Job>("POST", `/api/jobs/${encodeURIComponent(id)}/clarify`, { choice }),
  answers: () => request<{ answers: AnswerSummary[] }>("GET", "/api/answers"),
  answer: (id: string) => request<StoredAnswer>("GET", `/api/answers/${encodeURIComponent(id)}`),
  share: (id: string) =>
    request<{ share_slug: string; url: string }>("POST", `/api/answers/${encodeURIComponent(id)}/share`),
  unshare: (id: string) => request<void>("DELETE", `/api/answers/${encodeURIComponent(id)}/share`),
  shared: (slug: string) =>
    request<SharedAnswer>("GET", `/api/shared/${encodeURIComponent(slug)}`),
  notebookUrl: (id: string, format: "ipynb" | "py") =>
    `/api/answers/${encodeURIComponent(id)}/notebook.${format}`,
  sharedNotebookUrl: (slug: string, format: "ipynb" | "py") =>
    `/api/shared/${encodeURIComponent(slug)}/notebook.${format}`,
  exploreOptions: (signal?: AbortSignal) =>
    request<ExploreOptions>("GET", "/api/explore/options", undefined, signal),
  exploreMap: (
    query: { variable: string; kind: ExploreKind; year: number; month?: number | null },
    signal?: AbortSignal,
  ) => {
    const params = new URLSearchParams({ variable: query.variable, kind: query.kind, year: String(query.year) });
    if (query.kind === "month" && query.month) params.set("month", String(query.month));
    return request<MapLayer>("GET", `/api/explore/map?${params.toString()}`, undefined, signal);
  },
  exploreDistricts: () => request<{ districts: DistrictName[] }>("GET", "/api/explore/districts"),
  /** District ids are "state/district": the slash is part of the path, each half encoded. */
  exploreDistrict: (districtId: string, signal?: AbortSignal) =>
    request<DistrictPage>(
      "GET",
      `/api/explore/districts/${districtId.split("/").map(encodeURIComponent).join("/")}`,
      undefined,
      signal,
    ),
};

/** Jobs that are still executing - poll these. */
export function isActive(job: Job): boolean {
  return job.status === "queued" || job.status === "running";
}

/**
 * Worth retrying: the request may never have reached a running server - a
 * dropped connection, or a gateway error while a cold function starts
 * (P4-12). Not a 500 (the server ran and failed), and not a 503
 * ``at_capacity`` (the server is up and has said no).
 */
export function isTransient(error: unknown): boolean {
  if (!(error instanceof ApiError)) return false;
  if (error.status === 0 || error.status === 502 || error.status === 504) return true;
  return error.status === 503 && error.code !== "at_capacity";
}

/** A fresh idempotency key for one submission (see the server's client_request_id). */
export function newRequestId(): string {
  if (typeof crypto !== "undefined" && "randomUUID" in crypto) return crypto.randomUUID();
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
}

/**
 * Submit, retrying transient failures with backoff. Every attempt carries the
 * same idempotency key, so a retry after a response that was lost in transit
 * returns the job the first attempt created instead of charging the quota
 * twice.
 */
export async function submitWithRetry(
  question: string,
  requestId: string,
  { attempts = 4, baseDelayMs = 1000 }: { attempts?: number; baseDelayMs?: number } = {},
): Promise<Job> {
  for (let attempt = 0; ; attempt++) {
    try {
      return await api.submit(question, requestId);
    } catch (error) {
      if (attempt + 1 >= attempts || !isTransient(error)) throw error;
      await new Promise((resolve) => setTimeout(resolve, baseDelayMs * 2 ** attempt));
    }
  }
}
