import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it } from "vitest";

import { Select, type SelectOption } from "./ui";

type Fruit = "all" | "rain" | "temp";
const OPTIONS: SelectOption<Fruit>[] = [
  { value: "all", label: "All answers" },
  { value: "rain", label: "Rainfall" },
  { value: "temp", label: "Temperature" },
];

function Harness() {
  const [value, setValue] = useState<Fruit>("all");
  return (
    <>
      <Select label="Show" value={value} options={OPTIONS} onChange={setValue} />
      <output>{value}</output>
    </>
  );
}

describe("custom select (listbox)", () => {
  it("opens on click and chooses an option", async () => {
    render(<Harness />);
    const trigger = screen.getByRole("combobox", { name: "Show" });
    expect(trigger).toHaveTextContent("All answers");
    expect(trigger).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(trigger);
    expect(trigger).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("option", { name: "All answers" })).toHaveAttribute("aria-selected", "true");
    await userEvent.click(screen.getByRole("option", { name: "Temperature" }));
    expect(screen.getByRole("status")).toHaveTextContent("temp");
    expect(trigger).toHaveTextContent("Temperature");
    expect(trigger).toHaveAttribute("aria-expanded", "false");
  });

  it("works from the keyboard", async () => {
    render(<Harness />);
    const trigger = screen.getByRole("combobox", { name: "Show" });
    trigger.focus();
    await userEvent.keyboard("{ArrowDown}");
    expect(trigger).toHaveAttribute("aria-expanded", "true");
    await userEvent.keyboard("{ArrowDown}{Enter}");
    expect(screen.getByRole("status")).toHaveTextContent("rain");
    await userEvent.keyboard("{ArrowDown}t{Enter}");
    expect(screen.getByRole("status")).toHaveTextContent("temp");
    await userEvent.keyboard("{ArrowDown}{Escape}");
    expect(trigger).toHaveAttribute("aria-expanded", "false");
    expect(trigger).toHaveFocus();
  });
});
