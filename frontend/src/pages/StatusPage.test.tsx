import { screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { App } from "../App";
import { fakeApi, renderAt, signedOut } from "../test/helpers";

afterEach(() => vi.unstubAllGlobals());

describe("status page (P4-12)", () => {
  it("shows the service and each dataset's freshness as last recorded, stale included", async () => {
    fakeApi((_m, url) => {
      if (url === "/api/auth/me") return signedOut;
      if (url === "/api/status")
        return {
          status: 200,
          body: {
            status: "ok", version: "0.1.0", environment: "staging", job_execution: "inline",
            started_at: "2026-12-18T00:00:00Z", uptime_s: 2, store_present: true,
            data: [
              { product: "GPM_3IMERGDL", status: "stale", latest_day: "2026-12-14", expected_latest_day: "2026-12-17", message: "3 day(s) behind" },
              { product: "M2SDNXSLV", status: "unknown", message: "no freshness report found" },
            ],
          },
        };
      return undefined;
    });
    renderAt("/status", <App />);
    expect(await screen.findByText("Up")).toBeInTheDocument();
    expect(screen.getByText(/just woke up/)).toBeInTheDocument();
    const freshness = screen.getByRole("region", { name: "Data freshness" });
    const rainfall = within(freshness).getByRole("row", { name: /Rainfall/ });
    expect(rainfall).toHaveTextContent("stale");
    expect(rainfall).toHaveTextContent("2026-12-14");
    expect(within(freshness).getByRole("row", { name: /Temperature/ })).toHaveTextContent("unknown");
    expect(within(freshness).getByText(/3 day\(s\) behind/)).toBeInTheDocument();
  });
});
