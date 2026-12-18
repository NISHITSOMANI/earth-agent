import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { App } from "../App";
import { fakeApi, job, signedIn } from "../test/helpers";
import { ApiError, submitWithRetry } from "./api";
import { AuthProvider } from "./auth";
import { WakeProvider } from "./wake";

afterEach(() => vi.unstubAllGlobals());

function renderApp(path = "/", wake: { slowMs?: number; giveUpMs?: number } = {}) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <WakeProvider slowMs={wake.slowMs ?? 20} giveUpMs={wake.giveUpMs ?? 5000} firstRetryMs={10}>
        <AuthProvider>
          <App />
        </AuthProvider>
      </WakeProvider>
    </MemoryRouter>,
  );
}

const HEALTH = { status: 200, body: { status: "ok", version: "0.1.0", environment: "test", job_execution: "inline", started_at: "2026-12-18T00:00:00Z", uptime_s: 1, store_present: true } };

describe("cold-start handling (P4-12)", () => {
  it("shows 'waking up' while a slow first health check is pending, then clears it", async () => {
    let wake!: () => void;
    const awake = new Promise<void>((resolve) => (wake = resolve));
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      if (url === "/api/health") await awake;
      if (url === "/api/auth/me") return new Response(JSON.stringify(signedIn.body), { status: 200 });
      return new Response(JSON.stringify(HEALTH.body), { status: 200 });
    }));
    renderApp();
    expect(await screen.findByText("Waking up the server…")).toBeInTheDocument();
    wake();
    await waitFor(() => expect(screen.queryByText("Waking up the server…")).not.toBeInTheDocument());
  });

  it("keeps retrying through gateway errors while the function starts", async () => {
    let calls = 0;
    fakeApi((_m, url) => {
      if (url === "/api/auth/me") return signedIn;
      if (url === "/api/health") return ++calls < 3 ? { status: 502 } : HEALTH;
      return undefined;
    });
    renderApp();
    await waitFor(() => expect(calls).toBe(3));
    await waitFor(() => expect(screen.queryByText(/Waking up/)).not.toBeInTheDocument());
  });

  it("gives up with a clear message and a retry, never an endless spinner", async () => {
    let up = false;
    fakeApi((_m, url) => {
      if (url === "/api/auth/me") return signedIn;
      if (url === "/api/health") return up ? HEALTH : { status: 504 };
      return undefined;
    });
    renderApp("/", { giveUpMs: 60 });
    expect(await screen.findByText(/The server isn't answering/)).toBeInTheDocument();
    up = true;
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(screen.queryByText(/The server isn't answering/)).not.toBeInTheDocument());
  });

  it("queues a question typed while waking and sends it once the server answers", async () => {
    let wake!: () => void;
    const awake = new Promise<void>((resolve) => (wake = resolve));
    const posted: unknown[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      if (url === "/api/health") {
        await awake;
        return new Response(JSON.stringify(HEALTH.body), { status: 200 });
      }
      if (url === "/api/auth/me") return new Response(JSON.stringify(signedIn.body), { status: 200 });
      if (url === "/api/jobs") {
        posted.push(JSON.parse(String(init?.body)));
        return new Response(JSON.stringify(job({})), { status: 202 });
      }
      throw new Error(`unexpected ${url}`);
    }));
    renderApp();
    await userEvent.type(await screen.findByLabelText("Your question"), "Rain in Surat?");
    await userEvent.click(screen.getByRole("button", { name: "Ask" }));
    expect(await screen.findByText(/Queued - it will be sent as soon as the server is awake/)).toBeInTheDocument();
    expect(posted).toHaveLength(0);
    wake();
    await waitFor(() => expect(posted).toHaveLength(1));
  });
});

describe("submitWithRetry", () => {
  it("retries a transient failure with the same idempotency key", async () => {
    let attempts = 0;
    const { calls } = fakeApi((_m, url) => {
      if (url === "/api/jobs") return ++attempts < 3 ? { status: 502 } : { status: 202, body: job({}) };
      return undefined;
    });
    const result = await submitWithRetry("q", "key-123", { baseDelayMs: 1 });
    expect(result.id).toBe("job-1");
    expect(calls.map((c) => (c.body as { client_request_id: string }).client_request_id)).toEqual(["key-123", "key-123", "key-123"]);
  });

  it.each([
    [503, "at_capacity"],
    [500, "internal_error"],
    [429, "quota_exceeded"],
  ])("does not retry a definite answer (%s %s)", async (status, code) => {
    const { calls } = fakeApi(() => ({ status, body: { error: { code, message: "no", request_id: "r" } } }));
    await expect(submitWithRetry("q", "k", { baseDelayMs: 1 })).rejects.toBeInstanceOf(ApiError);
    expect(calls).toHaveLength(1);
  });
});
