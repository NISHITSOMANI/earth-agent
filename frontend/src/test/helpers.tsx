import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter } from "react-router-dom";
import { vi } from "vitest";

import type { Answer, Job, Step, TurnResult } from "../lib/api";
import { AuthProvider } from "../lib/auth";

type Handler = (method: string, url: string, body: unknown) => { status: number; body?: unknown } | undefined;

/**
 * Replace fetch with a scripted fake API. Unhandled requests fail the test
 * loudly rather than hanging, so a page calling an endpoint nobody expected
 * is caught.
 */
export function fakeApi(handler: Handler) {
  const calls: { method: string; url: string; body: unknown }[] = [];
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === "string" ? input : input.toString();
    const method = (init?.method ?? "GET").toUpperCase();
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ method, url, body });
    const reply = handler(method, url, body);
    if (reply === undefined) throw new Error(`unexpected request ${method} ${url}`);
    return new Response(reply.status === 204 ? null : JSON.stringify(reply.body ?? {}), {
      status: reply.status,
      headers: { "Content-Type": "application/json", "X-Request-ID": "req-test" },
    });
  });
  vi.stubGlobal("fetch", fetchMock);
  return { calls, fetchMock };
}

export const signedOut = { status: 401, body: { error: { code: "not_signed_in", message: "sign in", request_id: "r" } } };

export const signedIn = {
  status: 200,
  body: {
    user: { id: "u1", email: "tester@example.org", plan: "free", created_at: "2026-12-18T00:00:00Z" },
    quota: { unlimited: false, limit: 20, used: 3, remaining: 17, resets_at: "2027-01-01T00:00:00Z" },
  },
};

/** The product's default since ADR 0044: no monthly cap, so no count to show. */
export const signedInUnlimited = {
  status: 200,
  body: {
    user: { id: "u1", email: "tester@example.org", plan: "free", created_at: "2026-12-18T00:00:00Z" },
    quota: { unlimited: true, limit: null, used: 3, remaining: null, resets_at: "2027-01-01T00:00:00Z" },
  },
};

export function renderAt(path: string, ui: ReactElement) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider>{ui}</AuthProvider>
    </MemoryRouter>,
  );
}

// --- job fixtures ------------------------------------------------------------------


export function steps(decide: Step["state"], compose: Step["state"]): Step[] {
  const step = (name: string, label: string, state: Step["state"]): Step => ({
    name,
    label,
    state,
    started_at: state === "pending" || state === "skipped" ? null : "2026-12-18T00:00:00Z",
    finished_at: state === "done" ? "2026-12-18T00:00:01Z" : null,
    duration_ms: state === "done" ? 120 : null,
  });
  return [
    step("decide", "Reading the question and checking it can be answered", decide),
    step("compose", "Computing from NASA data, verifying it, and checking every number", compose),
  ];
}

export const ANSWER: Answer = {
  prose: "Total rainfall in Surat, Gujarat over 2023-06-01 to 2023-09-30 was 1333.26 mm.",
  confidence: "high",
  facts: { value: 1333.26 },
  caveats: [],
  limitation_texts: ["A daily value covers a UTC day, which for India runs 05:30 IST to 05:30 IST."],
  chart_data: [
    { date: "2023-06-01", value: 0.5 },
    { date: "2023-06-02", value: 12.25 },
    { date: "2023-06-03", value: null },
  ],
  baseline_chart_data: {},
  baseline_values: {},
  chart_meta: { variable: "precipitation", variable_label: "rainfall", units: "mm", period_label: "2023-06-01 to 2023-09-30" },
  map_data: { region_type: "district", label: "Surat, Gujarat", state: "Gujarat", district_ids: ["d-surat"] },
  provenance: {
    short_name: "GPM_3IMERGDL",
    title: "GPM IMERG Late Precipitation L3 1 day 0.1 degree x 0.1 degree V07",
    collection_version: "07",
    doi: "10.5067/GPM/IMERGDL/DAY/07",
    run: "late",
    quality_tier: "provisional",
    variable: "precipitation",
    native_units: "mm/day",
    display_units: "mm",
    period_label: "2023-06-01 to 2023-09-30",
    data_cutoff: "2026-12-14",
    data_cutoff_source: "store",
    method: "area-weighted mean of 0.1 degree cells over the district polygon",
    boundary_vintage: "LGD_Districts 2024",
    version_tokens: ["V07B"],
    limitation_codes: ["late_run_not_gauge_calibrated"],
    bibtex: "@misc{gpm_3imergdl_07,\n  title = {GPM IMERG Late}\n}",
    apa: "Huffman, G. J., et al. (2023). GPM IMERG Late Precipitation L3 1 day 0.1 degree x 0.1 degree V07. https://doi.org/10.5067/GPM/IMERGDL/DAY/07",
    citable: "GPM_3IMERGDL v07 (DOI: 10.5067/GPM/IMERGDL/DAY/07)",
  },
  provenance_note: null,
};

export function result(overrides: Partial<TurnResult>): TurnResult {
  return {
    status: "answered",
    reason_code: "",
    message: "",
    suggested_alternative: null,
    clarification: null,
    answer: null,
    spec: null,
    caveat_codes: [],
    ...overrides,
  };
}

export function job(overrides: Partial<Job>): Job {
  return {
    id: "job-1",
    status: "done",
    question: "How much rain fell in Surat district during the 2023 monsoon?",
    today: "2026-12-18",
    turns: 1,
    steps: steps("done", "done"),
    result: result({ status: "answered", answer: ANSWER }),
    error: null,
    created_at: "2026-12-18T00:00:00Z",
    updated_at: "2026-12-18T00:00:01Z",
    poll_after_ms: null,
    answer_id: "job-1.1",
    ...overrides,
  };
}
