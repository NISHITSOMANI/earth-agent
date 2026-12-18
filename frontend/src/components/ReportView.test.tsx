import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { Report } from "../lib/api";
import { ANSWER } from "../test/helpers";
import { AnswerView } from "./AnswerView";
import { ReportView } from "./ReportView";

const POINT = "The wettest day was 27 Jul 2023, with 61.94 mm.";

const REPORT: Report = {
  model: "qwen3.5:2b-q4_K_M",
  headline: "Pune, Maharashtra received 862.11 mm of rain during 1 Jun 2023 to 30 Sep 2023.",
  headline_by: "ai",
  key_points: [POINT],
  summary: "It was lower than all 10 years in 2013–2022.",
  figures: [
    { label: "Total rainfall", value: "862.11 mm" },
    { label: "Wettest day", value: "61.94 mm on 27 Jul 2023" },
  ],
  unavailable: [],
  analyses: ["wettest_day"],
  planned_by: "ai",
  sentences_dropped: 0,
};

describe("AI report (ADR 0038)", () => {
  it("shows the headline, points, summary and the app's own figures table", () => {
    render(<ReportView report={REPORT} />);
    expect(screen.getByText(REPORT.headline)).toBeInTheDocument();
    expect(screen.getByText(POINT)).toBeInTheDocument();
    expect(screen.getByText(REPORT.summary)).toBeInTheDocument();
    const table = screen.getByRole("table", { name: "The figures behind this report" });
    expect(within(table).getByRole("rowheader", { name: "Wettest day" })).toBeInTheDocument();
    expect(within(table).getByText("61.94 mm on 27 Jul 2023")).toBeInTheDocument();
  });

  it("says which model wrote it and that the app filled in the numbers", () => {
    render(<ReportView report={REPORT} />);
    expect(screen.getByText(/local AI model \(qwen3\.5:2b-q4_K_M\)/)).toBeInTheDocument();
    expect(screen.getByText(/the app filled in every number and date/)).toBeInTheDocument();
  });

  it("is honest about what was removed, replaced or could not be computed", () => {
    render(
      <ReportView
        report={{
          ...REPORT,
          headline_by: "app",
          sentences_dropped: 2,
          unavailable: [{ label: "Compared with normal", reason: "the store does not cover baseline 2001-2020" }],
        }}
      />,
    );
    expect(screen.getByText(/The headline is the app's own\./)).toBeInTheDocument();
    expect(screen.getByText(/2 sentences it wrote were removed for failing a check\./)).toBeInTheDocument();
    expect(screen.getByText("Compared with normal")).toBeInTheDocument();
    expect(screen.getByText(/does not cover baseline 2001-2020/)).toBeInTheDocument();
  });

  it("puts the report above the computed answer, which is still shown", () => {
    render(<AnswerView answer={{ ...ANSWER, report: REPORT }} answerId={null} />);
    expect(screen.getByRole("region", { name: "Report" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "The computed answer" })).toBeInTheDocument();
    expect(screen.getByText(ANSWER.prose)).toBeInTheDocument();
  });

  it("shows no report section when there is none", () => {
    render(<AnswerView answer={{ ...ANSWER, report: null }} answerId={null} />);
    expect(screen.queryByRole("region", { name: "Report" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "The computed answer" })).not.toBeInTheDocument();
  });
});
