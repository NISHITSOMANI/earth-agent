import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ANSWER } from "../test/helpers";
import { ResultTable } from "./ResultTable";

describe("result table (P4-07, cut from a map)", () => {
  it("shows the region and every recorded figure exactly as the facts carry it", () => {
    render(<ResultTable answer={ANSWER} />);
    const table = screen.getByRole("table");
    expect(within(table).getByText("Surat, Gujarat")).toBeInTheDocument();
    expect(within(table).getByText("1333.26 mm")).toBeInTheDocument();
    expect(within(table).getByText("2023-06-01 to 2023-09-30")).toBeInTheDocument();
  });

  it("describes a state result as an area-weighted mean of its districts", () => {
    render(
      <ResultTable
        answer={{ ...ANSWER, map_data: { region_type: "state", label: "Kerala", state: "Kerala", district_ids: ["a", "b", "c"] } }}
      />,
    );
    expect(screen.getByText("State - the area-weighted mean of its 3 districts")).toBeInTheDocument();
  });

  it("says plainly that no map is drawn, and draws none", () => {
    const { container } = render(<ResultTable answer={ANSWER} />);
    expect(screen.getByText(/No map is shown/)).toBeInTheDocument();
    expect(container.querySelector("svg")).toBeNull();
  });

  it("states an anomaly's departure as the signed percent it is, unitless", () => {
    render(<ResultTable answer={{ ...ANSWER, facts: { "anomaly.value": 874.7, "anomaly.normal": 780.82, "anomaly.percent": 12.0 } }} />);
    expect(screen.getByText("Departure from normal (%)").nextSibling).toHaveTextContent(/^12$/);
    expect(screen.getByText("Normal (baseline mean)").nextSibling).toHaveTextContent("780.82 mm");
  });
});
