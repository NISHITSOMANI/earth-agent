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
  chart_meta: { variable?: string; variable_label?: string; units?: string; period_label?: string };
  map_data: MapData;
  provenance: Provenance | null;
  provenance_note: string | null;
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
  clarification: { question: string; options: ClarificationOption[] } | null;
  answer: Answer | null;
  spec: Record<string, unknown> | null;
  caveat_codes: string[];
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

export interface Quota {
  limit: number;
  used: number;
  remaining: number;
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
  me: () => request<{ user: User; quota?: Quota }>("GET", "/api/auth/me"),
  signup: (email: string, password: string) =>
    request<{ user: User }>("POST", "/api/auth/signup", { email, password }),
  login: (email: string, password: string) =>
    request<{ user: User }>("POST", "/api/auth/login", { email, password }),
  logout: () => request<void>("POST", "/api/auth/logout"),
  submit: (question: string) => request<Job>("POST", "/api/jobs", { question }),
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
};

/** Jobs that are still executing - poll these. */
export function isActive(job: Job): boolean {
  return job.status === "queued" || job.status === "running";
}
