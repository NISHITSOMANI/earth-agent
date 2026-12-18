import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ANSWER } from "../test/helpers";
import { AnswerView } from "./AnswerView";
import { AnomalyChart, niceTicks, SeriesChart } from "./Charts";

describe("charts (P4-08)", () => {
  it("chooses round axis ticks that cover the data", () => {
    expect(niceTicks(0, 12.25)).toEqual([0, 5, 10, 15]);
    expect(niceTicks(-6.02, 4)[0]).toBeLessThanOrEqual(-6.02);
    expect(niceTicks(3, 3).length).toBeGreaterThan(1);
  });

  it("draws one column per day with data, and a missing day as a gap, never a zero", () => {
    const { container } = render(<SeriesChart title="Daily rainfall" points={ANSWER.chart_data} units="mm" kind="bars" />);
    expect(container.querySelectorAll("path.viz-bar")).toHaveLength(2);
  });

  it("reads each day from the keyboard, with the API's own value", () => {
    render(<SeriesChart title="Daily rainfall" points={ANSWER.chart_data} units="mm" kind="bars" />);
    const chart = screen.getByRole("img", { name: "Daily rainfall" });
    fireEvent.focus(chart);
    expect(within(chart).getByText("No data")).toBeInTheDocument(); // the last day is null
    fireEvent.keyDown(chart, { key: "ArrowLeft" });
    expect(within(chart).getByText("12.25 mm")).toBeInTheDocument();
    fireEvent.keyDown(chart, { key: "Home" });
    expect(within(chart).getByText("0.5 mm")).toBeInTheDocument();
  });

  it("breaks a temperature line at a missing day instead of bridging it", () => {
    const { container } = render(
      <SeriesChart
        title="Daily temperature"
        kind="line"
        units="degC"
        points={[
          { date: "2023-01-01", value: 3 },
          { date: "2023-01-02", value: null },
          { date: "2023-01-03", value: 5 },
          { date: "2023-01-04", value: 6 },
        ]}
      />,
    );
    const d = container.querySelector("path.viz-line")?.getAttribute("d") ?? "";
    expect(d.match(/M/g)).toHaveLength(2);
  });

  it("plots every baseline year and the period exactly as given, with the normal named", () => {
    const baseline = { "2014": 700.12, "2015": 655.4, "2016": 912.08 };
    render(
      <AnomalyChart title="Latur" baselineValues={baseline} value={874.7} normal={780.82} units="mm" periodLabel="2024-06-01 to 2024-09-30" />,
    );
    expect(screen.getByRole("img", { name: "2014: 700.12 mm" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "2016: 912.08 mm" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "2024-06-01 to 2024-09-30: 874.7 mm" })).toBeInTheDocument();
    expect(screen.getByText(/Normal \(baseline mean\): 780.82 mm/)).toBeInTheDocument();
  });

  it("shows the anomaly chart only for an anomaly answer, and a table of every daily value", () => {
    const anomaly = {
      ...ANSWER,
      facts: { "anomaly.value": 874.7, "anomaly.normal": 780.82 },
      baseline_values: { "2014": 700.12 },
    };
    const { rerender } = render(<AnswerView answer={ANSWER} answerId="a" />);
    expect(screen.queryByText(/against each baseline year/)).not.toBeInTheDocument();
    expect(screen.getByRole("img", { name: /Daily rainfall, Surat, Gujarat/ })).toBeInTheDocument();
    const dailyTable = screen.getAllByRole("table")[0]!;
    const rows = within(dailyTable).getAllByRole("row");
    expect(rows.map((row) => row.textContent)).toEqual(["Date (UTC day)Value (mm)", "2023-06-010.5", "2023-06-0212.25", "2023-06-03no data"]);
    rerender(<AnswerView answer={anomaly} answerId="a" />);
    expect(screen.getByText(/against each baseline year/)).toBeInTheDocument();
  });
});
