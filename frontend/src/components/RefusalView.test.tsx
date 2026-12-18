import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { result } from "../test/helpers";
import { RefusalView, ruleFor } from "./RefusalView";

// Every reason code the gold refusal set (benchmark/gold_v0.yaml R01-R08)
// actually produces today, plus the other rules refuse.py can emit.
const GOLD_CODES = [
  "sub_grid_scale", // R01 farm, R07 coordinates
  "variable_out_of_scope", // R02 air quality, R03 soil moisture
  "future_date", // R04
  "before_record_start", // R05
  "boundary_changed", // R06
  "run_unavailable_for_period", // R08
];
const OTHER_CODES = [
  "latency_unavailable",
  "after_record_end",
  "run_policy_unsupported",
  "state_incomplete",
  "variable_not_found",
  "region_not_found",
  "date_not_found",
  "clarification_invalid_choice",
  "period_not_complete",
  "comparison_not_understood",
];

describe("refusal UX (P4-10)", () => {
  it.each([...GOLD_CODES, ...OTHER_CODES])("gives %s its own plain-language explanation", (code) => {
    const rule = ruleFor(code);
    expect(rule.title).not.toBe(ruleFor("an_unknown_code").title);
    expect(rule.why.length).toBeGreaterThan(40);
  });

  it("gives each refusal rule a distinct title", () => {
    const titles = [...GOLD_CODES, ...OTHER_CODES].map((code) => ruleFor(code).title);
    expect(new Set(titles).size).toBe(titles.length);
  });

  it("groups spec-level problems under one explanation, never a blank", () => {
    expect(ruleFor("baseline_too_short").title).toBe("The question needs adjusting");
    expect(ruleFor("anomaly_period_too_long").title).toBe("The question needs adjusting");
  });

  it("shows the server's specific message and alternative verbatim, plus askable examples", async () => {
    const onAsk = vi.fn();
    render(
      <RefusalView
        onAsk={onAsk}
        result={result({
          status: "refused",
          reason_code: "sub_grid_scale",
          message: "a single coordinate or farm/village/field is far finer than this product's grid resolution",
          suggested_alternative: "ask about the district (or state) it lies in instead",
        })}
      />,
    );
    expect(screen.getByText("That is smaller than the data can see.")).toBeInTheDocument();
    expect(screen.getByText(/far finer than this product's grid resolution/)).toBeInTheDocument();
    expect(screen.getByText(/ask about the district \(or state\) it lies in instead/)).toBeInTheDocument();
    expect(screen.getByText(/never count against your monthly answers/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "How much rain fell in Surat district during the 2023 monsoon?" }));
    expect(onAsk).toHaveBeenCalledWith("How much rain fell in Surat district during the 2023 monsoon?");
  });

  it("offers the server's suggested question as one click (ADR 0039)", async () => {
    const onAsk = vi.fn();
    const offered = "Total rainfall in Ahmadabad from 2026-01-01 to 2026-12-18";
    render(
      <RefusalView
        onAsk={onAsk}
        result={result({
          status: "refused",
          reason_code: "period_not_complete",
          message: "the period runs to 2026-12-31",
          suggested_question: offered,
        })}
      />,
    );
    expect(screen.getByText("That period isn't over yet.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: `Ask: “${offered}”` }));
    expect(onAsk).toHaveBeenCalledWith(offered);
  });

  it("offers no suggested question when there is none", () => {
    render(<RefusalView onAsk={vi.fn()} result={result({ status: "refused", reason_code: "future_date", message: "m" })} />);
    expect(screen.queryByRole("button", { name: /^Ask:/ })).not.toBeInTheDocument();
  });

  it("still renders an unknown future rule, with the server's message intact", () => {
    render(<RefusalView result={result({ status: "refused", reason_code: "some_new_rule", message: "a reason from a rule added later" })} />);
    expect(screen.getByText("This question can't be answered.")).toBeInTheDocument();
    expect(screen.getByText("a reason from a rule added later")).toBeInTheDocument();
  });
});
