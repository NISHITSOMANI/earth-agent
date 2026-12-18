import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter } from "react-router-dom";
import { vi } from "vitest";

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
    quota: { limit: 20, used: 3, remaining: 17, resets_at: "2027-01-01T00:00:00Z" },
  },
};

export function renderAt(path: string, ui: ReactElement) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider>{ui}</AuthProvider>
    </MemoryRouter>,
  );
}
