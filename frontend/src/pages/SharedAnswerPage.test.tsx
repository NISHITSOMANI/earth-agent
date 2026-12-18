import { screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { App } from "../App";
import { ANSWER, fakeApi, renderAt, result, signedOut } from "../test/helpers";

afterEach(() => vi.unstubAllGlobals());

const SHARED = {
  question: "How much rain fell in Surat district during the 2023 monsoon?",
  today: "2026-12-18",
  status: "answered",
  result: result({ status: "answered", answer: ANSWER }),
  versions: { earth_agent: "0.1.0" },
  created_at: "2026-12-18T04:00:00Z",
  share_slug: "slug-abc",
};

describe("shared answer page (P4-11)", () => {
  it("opens read-only, with full provenance and a citation footer, without signing in", async () => {
    fakeApi((_m, url) => {
      if (url === "/api/auth/me") return signedOut;
      if (url === "/api/shared/slug-abc") return { status: 200, body: SHARED };
      return undefined;
    });
    renderAt("/a/slug-abc", <App />);
    expect(await screen.findByRole("heading", { name: SHARED.question })).toBeInTheDocument();
    expect(screen.getByText(ANSWER.prose)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: ANSWER.provenance!.doi })).toBeInTheDocument();
    const footer = screen.getByRole("contentinfo", { name: "How to cite this answer" });
    expect(footer).toHaveTextContent('earth-agent (2026). Answer to "How much rain fell in Surat district during the 2023 monsoon?"');
    expect(footer).toHaveTextContent("GPM_3IMERGDL v07, doi:10.5067/GPM/IMERGDL/DAY/07");
    expect(footer).toHaveTextContent("/a/slug-abc");
    expect(screen.getByRole("link", { name: "Download notebook (.ipynb)" })).toHaveAttribute("href", "/api/shared/slug-abc/notebook.ipynb");
    // Read-only: no way to ask, share or unshare from here.
    expect(screen.queryByRole("button", { name: /Share|Stop sharing|Ask/ })).not.toBeInTheDocument();
  });

  it("says plainly when a link is not (or no longer) shared", async () => {
    fakeApi((_m, url) => {
      if (url === "/api/auth/me") return signedOut;
      if (url === "/api/shared/gone")
        return { status: 404, body: { error: { code: "shared_answer_not_found", message: "x", request_id: "r" } } };
      return undefined;
    });
    renderAt("/a/gone", <App />);
    expect(await screen.findByText(/may have been unshared/)).toBeInTheDocument();
  });
});
