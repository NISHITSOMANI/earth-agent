import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { ANSWER } from "../test/helpers";
import { AnswerView } from "./AnswerView";

const P = ANSWER.provenance!;

describe("provenance panel (P4-09)", () => {
  it("shows every U2 field", () => {
    render(<AnswerView answer={ANSWER} answerId="job-1.1" />);
    expect(screen.getByText(P.short_name)).toBeInTheDocument(); // dataset short name
    expect(screen.getByRole("row", { name: /Version 07/ })).toBeInTheDocument(); // version
    expect(screen.getByRole("link", { name: P.doi })).toHaveAttribute("href", `https://doi.org/${P.doi}`); // DOI
    expect(screen.getByText(/Provisional · late run/)).toBeInTheDocument(); // run type
    expect(screen.getByRole("row", { name: /Period answered/ })).toHaveTextContent(P.period_label); // date range
    expect(screen.getByRole("row", { name: /Data cut-off/ })).toHaveTextContent("2026-12-14"); // cut-off
    expect(screen.getByRole("row", { name: /Method/ })).toHaveTextContent(P.method); // method
    expect(screen.getByText(P.apa)).toBeInTheDocument(); // APA citation
    expect(screen.getByText(/@misc\{gpm_3imergdl_07/)).toBeInTheDocument(); // BibTeX
    const notebook = screen.getByRole("link", { name: "Download notebook (.ipynb)" }); // notebook
    expect(notebook).toHaveAttribute("href", "/api/answers/job-1.1/notebook.ipynb");
    expect(screen.getByRole("link", { name: "Download script (.py)" })).toHaveAttribute("href", "/api/answers/job-1.1/notebook.py");
  });

  it("copies the APA citation and the BibTeX exactly as the server built them", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal("navigator", { ...navigator, clipboard: { writeText } });
    render(<AnswerView answer={ANSWER} answerId="job-1.1" />);
    await userEvent.click(screen.getByRole("button", { name: "Copy APA citation" }));
    await userEvent.click(screen.getByRole("button", { name: "Copy BibTeX" }));
    expect(writeText).toHaveBeenNthCalledWith(1, P.apa);
    expect(writeText).toHaveBeenNthCalledWith(2, P.bibtex);
    await waitFor(() => expect(screen.getAllByText("Copied").length).toBeGreaterThan(0));
    vi.unstubAllGlobals();
  });

  it("says so when copying is not possible, instead of failing silently", async () => {
    vi.stubGlobal("navigator", { ...navigator, clipboard: { writeText: vi.fn().mockRejectedValue(new Error("denied")) } });
    render(<AnswerView answer={ANSWER} answerId="job-1.1" />);
    await userEvent.click(screen.getByRole("button", { name: "Copy APA citation" }));
    expect(await screen.findByText(/Copy failed/)).toBeInTheDocument();
    vi.unstubAllGlobals();
  });

  it("explains a missing citation panel instead of hiding it", () => {
    render(<AnswerView answer={{ ...ANSWER, provenance: null, provenance_note: "a provenance panel could not be built" }} answerId="x" />);
    expect(screen.getByText("a provenance panel could not be built")).toBeInTheDocument();
  });
});
