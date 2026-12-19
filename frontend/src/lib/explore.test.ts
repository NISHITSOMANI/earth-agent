import { describe, expect, it } from "vitest";

import { bandOf, formatDeparture, formatValue, RAIN_BANDS, TEMP_BANDS } from "./explore";

describe("the explorer's bands (ADR 0043)", () => {
  it("uses IMD's rainfall categories, edges included", () => {
    const band = (d: number) => bandOf("precipitation", d)?.key;
    expect(band(60)).toBe("high2");
    expect(band(59.9)).toBe("high1");
    expect(band(20)).toBe("high1");
    expect(band(19.9)).toBe("normal");
    expect(band(0)).toBe("normal");
    expect(band(-19.9)).toBe("normal");
    expect(band(-20)).toBe("low1");
    expect(band(-59.9)).toBe("low1");
    expect(band(-60)).toBe("low2");
    expect(band(-100)).toBe("low2");
  });

  it("bands temperature by degrees", () => {
    const band = (d: number) => bandOf("temperature_mean", d)?.key;
    expect(band(1.5)).toBe("high2");
    expect(band(0.5)).toBe("high1");
    expect(band(0.4)).toBe("normal");
    expect(band(-0.5)).toBe("low1");
    expect(band(-1.5)).toBe("low2");
  });

  it("gives no band, never a neutral one, when there is no departure", () => {
    expect(bandOf("precipitation", null)).toBeNull();
    expect(bandOf("precipitation", Number.NaN)).toBeNull();
  });

  it("uses a neutral grey for normal and a different hue on each side", () => {
    for (const bands of [RAIN_BANDS, TEMP_BANDS]) {
      expect(bands[2]!.color).toBe("#efefef");
      expect(bands[0]!.color).not.toBe(bands[4]!.color);
    }
  });

  it("writes figures as the API sent them, with a direction in words", () => {
    expect(formatValue(815.79, "mm")).toMatch(/815\.79 mm/);
    expect(formatValue(23.31, "degC")).toMatch(/23\.31 °C/);
    expect(formatValue(null, "mm")).toBe("–");
    expect(formatDeparture(-28.5, "percent")).toBe("28.5% below normal");
    expect(formatDeparture(1.55, "degC")).toBe("1.55 °C above normal");
    expect(formatDeparture(0, "percent")).toBe("at normal");
    expect(formatDeparture(null, "percent")).toBe("no departure stated");
  });
});
