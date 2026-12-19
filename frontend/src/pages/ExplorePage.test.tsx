import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { App } from "../App";
import type { DistrictPage, MapCell, MapLayer } from "../lib/api";
import { fakeApi, renderAt, signedOut } from "../test/helpers";

// A three-district drawing instead of the real 785: what is under test is the
// page, not the shapes (tests/test_explore.py checks the real drawing).
vi.mock("../assets/india-districts.json", () => ({
  default: {
    width: 100,
    height: 100,
    districts: [
      { id: "gujarat/surat", name: "Surat", state: "Gujarat", d: "M0 0l10 0 0 10z" },
      { id: "maharashtra/pune", name: "Pune", state: "Maharashtra", d: "M20 0l10 0 0 10z" },
      { id: "andhra-pradesh/prakasam", name: "Prakasam", state: "Andhra Pradesh", d: "M40 0l10 0 0 10z" },
    ],
    states: [{ state: "Gujarat", d: "M0 0l10 0 0 10z" }],
    country: "M0 0l100 0 0 100z",
    attribution: "test",
  },
}));

afterEach(() => vi.unstubAllGlobals());

const OPTIONS = {
  variables: [
    {
      value: "precipitation",
      label: "Rainfall",
      first_year: 2022,
      latest_day: "2026-12-17",
      last_month: { year: 2026, month: 11 },
      last_monsoon: 2026,
      normal: "the 10 years before",
    },
    {
      value: "temperature_mean",
      label: "Average temperature",
      first_year: 1980,
      latest_day: "2026-12-01",
      last_month: { year: 2026, month: 11 },
      last_monsoon: 2026,
      normal: "2001-2020 reference normal",
    },
  ],
  kinds: ["month", "monsoon"],
  today: "2026-12-19",
};

const SURAT_PROSE =
  "The total rainfall in Surat, Gujarat over 2026-06-01 to 2026-09-30 was 1200 mm, 200 mm above the 2016-2025 normal of 1000 mm (a trailing baseline). That is 20% above normal.";

function cell(overrides: Partial<MapCell>): MapCell {
  return {
    district_id: "gujarat/surat",
    name: "Surat",
    state: "Gujarat",
    status: "ok",
    code: "",
    reason: "",
    value: 1200,
    normal: 1000,
    departure: 20,
    percentile: 90,
    confidence: "high",
    prose: SURAT_PROSE,
    ...overrides,
  };
}

const LAYER: MapLayer = {
  variable: "precipitation",
  variable_label: "Rainfall",
  kind: "monsoon",
  period: { start: "2026-06-01", end: "2026-09-30", label: "2026 monsoon (June to September)" },
  units: "mm",
  departure_units: "percent",
  baseline: { label: "2016-2025", kind: "trailing", first_year: 2016, last_year: 2025 },
  counts: { ok: 2, refused: 1, no_number: 0 },
  districts: [
    cell({}),
    cell({ district_id: "maharashtra/pune", name: "Pune", state: "Maharashtra", value: 700, normal: 1000, departure: -30, prose: "Pune's answer." }),
    cell({
      district_id: "andhra-pradesh/prakasam",
      name: "Prakasam",
      state: "Andhra Pradesh",
      status: "refused",
      code: "boundary_changed",
      reason: "Markapuram was carved out of Prakasam; the polygon here is the pre-split Prakasam.",
      value: null,
      normal: null,
      departure: null,
      prose: "",
    }),
  ],
  provenance: { citable: "GPM_3IMERGDL v07 (DOI: 10.5067/GPM/IMERGDL/DAY/07)", data_cutoff: "2026-12-17" },
  computed_on: "2026-12-19",
  seconds: 28,
};

function explorerApi(extra?: (method: string, url: string) => { status: number; body?: unknown } | undefined) {
  return fakeApi((method, url) => {
    const handled = extra?.(method, url);
    if (handled) return handled;
    if (url === "/api/auth/me") return signedOut;
    if (url === "/api/explore/options") return { status: 200, body: OPTIONS };
    if (url === "/api/explore/districts")
      return {
        status: 200,
        body: {
          districts: LAYER.districts.map((c) => ({
            district_id: c.district_id,
            name: c.name,
            state: c.state,
            answerable: c.status !== "refused",
          })),
        },
      };
    if (url.startsWith("/api/explore/map")) return { status: 200, body: LAYER };
    return undefined;
  });
}

describe("Explore India (ADR 0043)", () => {
  it("opens on the newest monsoon and shows every district's answer on the map and in the table", async () => {
    const { calls } = explorerApi();
    renderAt("/explore", <App />);
    expect(await screen.findByRole("heading", { name: "Rainfall in the 2026 monsoon, against normal" })).toBeInTheDocument();
    expect(await screen.findByRole("img", { name: /Map of India's districts/ })).toBeInTheDocument();
    expect(calls.some((c) => c.url === "/api/explore/map?variable=precipitation&kind=monsoon&year=2026")).toBe(true);

    // The legend counts districts per band, and names the hatched "no figure".
    const legend = screen.getByLabelText("Legend");
    expect(within(legend).getByText("Excess (20–59% above)").parentElement).toHaveTextContent("1 districts");
    expect(within(legend).getByText("Deficient (20–59% below)").parentElement).toHaveTextContent("1 districts");
    expect(within(legend).getByText("No figure (refused or withheld)").parentElement).toHaveTextContent("1 districts");

    // The table is the accessible way to every figure, wettest first.
    const table = screen.getByRole("table");
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows[0]).toHaveTextContent("Surat");
    expect(rows[0]).toHaveTextContent("20% above normal");
    expect(rows[1]).toHaveTextContent("30% below normal");
    expect(rows[2]).toHaveTextContent("Refused: its boundary has changed");
    // Rainfall: the UTC day is stated.
    expect(screen.getByText(/Each rainfall day is a UTC day/)).toBeInTheDocument();
    expect(screen.getByText(/not an authenticated Survey of India map/)).toBeInTheDocument();
  });

  it("shows a district's answer word for word when it is chosen", async () => {
    explorerApi();
    renderAt("/explore", <App />);
    const table = await screen.findByRole("table");
    await userEvent.click(within(table).getByRole("button", { name: "Surat" }));
    const panel = screen.getByRole("region", { name: "Surat, Gujarat" });
    expect(within(panel).getByText(SURAT_PROSE)).toBeInTheDocument();
    expect(within(panel).getByText("Excess (20–59% above)")).toBeInTheDocument();
    expect(within(panel).getByRole("link", { name: /Open Surat's page/ })).toHaveAttribute("href", "/districts/gujarat/surat");
  });

  it("shows a refused district's reason, never a figure", async () => {
    explorerApi();
    renderAt("/explore", <App />);
    const table = await screen.findByRole("table");
    await userEvent.click(within(table).getByRole("button", { name: "Prakasam" }));
    const panel = screen.getByRole("region", { name: "Prakasam, Andhra Pradesh" });
    expect(within(panel).getByText(/the polygon here is the pre-split Prakasam/)).toBeInTheDocument();
    expect(within(panel).queryByText(/normal/i)).not.toBeInTheDocument();
  });

  it("asks for a month map when Month is chosen, and keeps the choice in the address", async () => {
    const { calls } = explorerApi();
    renderAt("/explore", <App />);
    await screen.findByRole("img", { name: /Map of India's districts/ });
    await userEvent.click(screen.getByRole("button", { name: "Month" }));
    await waitFor(() =>
      expect(calls.some((c) => c.url === "/api/explore/map?variable=precipitation&kind=month&year=2026&month=11")).toBe(
        true,
      ),
    );
  });

  it("says why a map cannot be shown", async () => {
    explorerApi((_method, url) =>
      url.startsWith("/api/explore/map")
        ? {
            status: 422,
            body: { error: { code: "period_not_complete", message: "the period has not finished yet" } },
          }
        : undefined,
    );
    renderAt("/explore?variable=precipitation&kind=monsoon&year=2026", <App />);
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("No map for the 2026 monsoon.");
    expect(alert).toHaveTextContent("the period has not finished yet");
  });

  it("finds a district by name and links to its page", async () => {
    explorerApi();
    renderAt("/explore", <App />);
    await screen.findByRole("table");
    await userEvent.type(screen.getByPlaceholderText("Find a district…"), "pu");
    const results = await screen.findByRole("list", { name: "Matching districts" });
    expect(within(results).getByRole("link", { name: /Pune/ })).toHaveAttribute("href", "/districts/maharashtra/pune");
  });
});

const PAGE: DistrictPage = {
  district: {
    district_id: "maharashtra/pune",
    name: "Pune",
    state: "Maharashtra",
    answerable: true,
    status: "available",
    status_reason: "",
    caveats: [],
    lgd_code: 490,
    same_name_elsewhere: [],
  },
  refusal: null,
  sections: [
    {
      variable: "precipitation",
      variable_label: "Rainfall",
      units: "mm",
      departure_units: "percent",
      baseline_label: "2016-2025",
      months: [
        {
          label: "Nov 2026",
          month: 11,
          start: "2026-11-01",
          end: "2026-11-30",
          status: "ok",
          code: "",
          reason: "",
          value: 21.67,
          normal: 10.88,
          departure: 99.2,
          percentile: 95,
          baseline_label: "2016-2025",
          prose: "…",
        },
      ],
      years: [
        { year: 2012, status: "ok", code: "", reason: "", value: 665.14 },
        { year: 2019, status: "ok", code: "", reason: "", value: 2033.59 },
      ],
      highest_year: 2019,
      lowest_year: 2012,
      provenance: { citable: "GPM_3IMERGDL v07 (DOI: 10.5067/GPM/IMERGDL/DAY/07)" },
    },
  ],
  questions: ["How much rain fell in Pune during the 2025 monsoon?"],
  boundary_vintage: {},
};

describe("a district's page (ADR 0043)", () => {
  it("shows the district's figures as its answers stated them", async () => {
    fakeApi((_method, url) => {
      if (url === "/api/auth/me") return signedOut;
      if (url === "/api/explore/districts/maharashtra/pune") return { status: 200, body: PAGE };
      return undefined;
    });
    renderAt("/districts/maharashtra/pune", <App />);
    expect(await screen.findByRole("heading", { level: 1, name: "Pune" })).toBeInTheDocument();
    const latest = screen.getByText("Latest month · Nov 2026").parentElement!;
    expect(latest).toHaveTextContent("21.67 mm");
    expect(latest).toHaveTextContent("99.2% above normal");
    expect(screen.getByText("Wettest year since 2012").parentElement).toHaveTextContent("2019");
    expect(screen.getByText("Driest year since 2012").parentElement).toHaveTextContent("665.14 mm");
    expect(screen.getByRole("img", { name: /Rainfall, last 1 months/ })).toBeInTheDocument();
    expect(screen.getByText(/Each rainfall day is a UTC day/)).toBeInTheDocument();
  });

  it("asks a checked question on the Ask page", async () => {
    fakeApi((_method, url) => {
      if (url === "/api/auth/me") return signedOut;
      if (url === "/api/explore/districts/maharashtra/pune") return { status: 200, body: PAGE };
      return undefined;
    });
    renderAt("/districts/maharashtra/pune", <App />);
    await userEvent.click(await screen.findByRole("button", { name: /How much rain fell in Pune/ }));
    expect(await screen.findByRole("heading", { name: "Ask about rainfall or temperature" })).toBeInTheDocument();
  });

  it("gives a refused district the refusal and no figures", async () => {
    fakeApi((_method, url) => {
      if (url === "/api/auth/me") return signedOut;
      if (url === "/api/explore/districts/andhra-pradesh/prakasam")
        return {
          status: 200,
          body: {
            ...PAGE,
            district: { ...PAGE.district, district_id: "andhra-pradesh/prakasam", name: "Prakasam", answerable: false },
            refusal: { code: "boundary_changed", message: "The polygon here is the pre-split Prakasam." },
            sections: [],
            questions: [],
          },
        };
      return undefined;
    });
    renderAt("/districts/andhra-pradesh/prakasam", <App />);
    expect(await screen.findByText(/The polygon here is the pre-split Prakasam/)).toBeInTheDocument();
    expect(screen.getByText("Refused")).toBeInTheDocument();
    expect(screen.queryByRole("img")).not.toBeInTheDocument();
  });

  it("says so when there is no such district", async () => {
    fakeApi((_method, url) => {
      if (url === "/api/auth/me") return signedOut;
      if (url.startsWith("/api/explore/districts/"))
        return { status: 404, body: { error: { code: "district_not_found", message: "no" } } };
      return undefined;
    });
    renderAt("/districts/nowhere/at-all", <App />);
    expect(await screen.findByRole("alert")).toHaveTextContent("There is no district at this address.");
  });
});
