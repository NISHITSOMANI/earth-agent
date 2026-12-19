/**
 * How the explorer shows a departure from normal (ADR 0043).
 *
 * Every value shown is one the API sent, exactly as the composed answer stated
 * it. Nothing here computes a climate figure: this file only decides which
 * colour band a departure falls in and how to write it down.
 *
 * Colours: a diverging scale, two hues around a neutral grey, two steps per
 * side, each side validated as an ordered ramp and the two poles checked
 * against each other for colour-blind separation (dataviz validator). Rainfall
 * runs brown (dry) to blue (wet); temperature runs blue (cooler) to red
 * (warmer). Bands, never a continuous ramp: a reader can name a band.
 */
import type { CellStatus } from "./api";

export type BandKey = "low2" | "low1" | "normal" | "high1" | "high2";

export interface Band {
  key: BandKey;
  label: string;
  color: string;
  /** Text colour that reads on ``color`` (4.5:1 or better). */
  ink: string;
}

export const NEUTRAL = "#efefef";

/**
 * India Meteorological Department's rainfall categories, by percent departure
 * from normal: large deficient, deficient, normal (within 19%), excess, large
 * excess. Using IMD's own bands means a reader in India already knows them.
 */
export const RAIN_BANDS: Band[] = [
  { key: "low2", label: "Large deficient (60% or more below)", color: "#93500c", ink: "#ffffff" },
  { key: "low1", label: "Deficient (20–59% below)", color: "#d9a35e", ink: "#1c1830" },
  { key: "normal", label: "Normal (within 19%)", color: NEUTRAL, ink: "#1c1830" },
  { key: "high1", label: "Excess (20–59% above)", color: "#7eb0e3", ink: "#1c1830" },
  { key: "high2", label: "Large excess (60% or more above)", color: "#1d5ca6", ink: "#ffffff" },
];

export const TEMP_BANDS: Band[] = [
  { key: "low2", label: "1.5 °C or more cooler", color: "#2a5fae", ink: "#ffffff" },
  { key: "low1", label: "0.5–1.5 °C cooler", color: "#8db6e6", ink: "#1c1830" },
  { key: "normal", label: "Within 0.5 °C of normal", color: NEUTRAL, ink: "#1c1830" },
  { key: "high1", label: "0.5–1.5 °C warmer", color: "#ee9c83", ink: "#1c1830" },
  { key: "high2", label: "1.5 °C or more warmer", color: "#b8322a", ink: "#ffffff" },
];

export function isRain(variable: string): boolean {
  return variable === "precipitation";
}

export function bandsFor(variable: string): Band[] {
  return isRain(variable) ? RAIN_BANDS : TEMP_BANDS;
}

/** The band a departure falls in, or null when there is no departure to colour. */
export function bandOf(variable: string, departure: number | null): Band | null {
  if (departure === null || !Number.isFinite(departure)) return null;
  const bands = bandsFor(variable);
  const [strong, weak] = isRain(variable) ? [60, 20] : [1.5, 0.5];
  if (departure >= strong) return bands[4]!;
  if (departure >= weak) return bands[3]!;
  if (departure > -weak) return bands[2]!;
  if (departure > -strong) return bands[1]!;
  return bands[0]!;
}

export function unitLabel(units: string): string {
  return units === "degC" ? "°C" : units;
}

/** A figure as the API sent it, with its unit. */
export function formatValue(value: number | null, units: string): string {
  if (value === null) return "–";
  const text = value.toLocaleString(undefined, { maximumFractionDigits: 2 });
  return units === "degC" ? `${text} °C` : `${text} ${unitLabel(units)}`;
}

/** "20% above normal", "1.5 °C below normal", "at normal". */
export function formatDeparture(departure: number | null, departureUnits: string): string {
  if (departure === null) return "no departure stated";
  if (departure === 0) return "at normal";
  const size = Math.abs(departure).toLocaleString(undefined, { maximumFractionDigits: 2 });
  const amount = departureUnits === "percent" ? `${size}%` : `${size} ${unitLabel(departureUnits)}`;
  return `${amount} ${departure > 0 ? "above" : "below"} normal`;
}

/** A short reason a district has no figure, for a tooltip; the full one is in the panel. */
export function shortReason(status: CellStatus, code: string): string {
  if (status === "refused") {
    if (code === "boundary_changed") return "Refused: its boundary has changed since our boundary data";
    return "Refused for this period";
  }
  if (code === "period_incomplete") return "No figure: days are missing from the data";
  if (code.startsWith("baseline")) return "No figure: the normal cannot be built";
  return "No figure: the check before showing it failed";
}

export const MONTHS = [
  "January",
  "February",
  "March",
  "April",
  "May",
  "June",
  "July",
  "August",
  "September",
  "October",
  "November",
  "December",
];

/** The variable's noun for "wettest"/"warmest" lines on a district page. */
export function extremes(variable: string): { high: string; low: string } {
  return isRain(variable) ? { high: "Wettest year", low: "Driest year" } : { high: "Warmest year", low: "Coolest year" };
}

/** IMERG days are UTC days. Every view that shows rainfall says so. */
export const UTC_NOTE =
  "Each rainfall day is a UTC day (05:30 to 05:30 India time), the way NASA's IMERG records it.";

export const MAP_NOTICE =
  "District boundaries as drawn in the Local Government Directory layer (LGD_Districts, vintage July 2023), " +
  "showing India's external boundaries as India claims them. Simplified for display; not an authenticated " +
  "Survey of India map.";
