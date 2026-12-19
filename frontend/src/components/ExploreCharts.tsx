/**
 * The district page's charts (ADR 0043): recent months against their normal,
 * and every complete year.
 *
 * Every plotted value is one the API sent, as its composed answer stated it.
 * Nothing here sums, averages or rescales (ADR 0010); the only arithmetic is
 * layout. One series per chart, so the title names it: in the months chart
 * each month is coloured by its band (the map's colours, explained in the
 * chart's own key) and the normal is a dark tick. Rainfall months are bars
 * from zero; temperature months are a stem from the normal to the value,
 * because a temperature bar cut off at 15 °C would mislead. In the years
 * chart the highest and lowest years are labelled directly. Every value is
 * also in the table under each chart, and hover and keyboard focus show the
 * same tooltip.
 */
import { useId, useState } from "react";

import type { ProfileMonth, ProfileYear } from "../lib/api";
import { bandOf, bandsFor, formatDeparture, formatValue, unitLabel } from "../lib/explore";
import { niceTicks } from "./Charts";

const W = 640;
const H = 240;
const M = { top: 20, right: 12, bottom: 34, left: 52 };
const PW = W - M.left - M.right;
const PH = H - M.top - M.bottom;

function scale(lo: number, hi: number) {
  return (v: number) => M.top + PH - ((v - lo) / (hi - lo || 1)) * PH;
}

function axisRange(values: number[], startAtZero: boolean): { lo: number; hi: number; ticks: number[] } {
  const finite = values.filter(Number.isFinite);
  const min = finite.length ? Math.min(...finite) : 0;
  const max = finite.length ? Math.max(...finite) : 1;
  const ticks = niceTicks(startAtZero ? Math.min(0, min) : min, max);
  return { lo: ticks[0]!, hi: ticks[ticks.length - 1]!, ticks };
}

function YAxis({ ticks, y, units }: { ticks: number[]; y: (v: number) => number; units: string }) {
  return (
    <g className="chart-axis" aria-hidden="true">
      {ticks.map((t) => (
        <g key={t}>
          <line x1={M.left} x2={W - M.right} y1={y(t)} y2={y(t)} className="chart-grid" />
          <text x={M.left - 8} y={y(t)} dy="0.32em" textAnchor="end">
            {t.toLocaleString()}
          </text>
        </g>
      ))}
      <text x={M.left - 8} y={M.top - 8} textAnchor="end" className="chart-unit">
        {unitLabel(units)}
      </text>
    </g>
  );
}

export function MonthsChart({
  months,
  variable,
  units,
  departureUnits,
  title,
}: {
  months: ProfileMonth[];
  variable: string;
  units: string;
  departureUnits: string;
  title: string;
}) {
  const id = useId();
  const [active, setActive] = useState<number | null>(null);
  const values = months.flatMap((m) => [m.value ?? NaN, m.normal ?? NaN]);
  const rain = variable === "precipitation";
  const { lo, hi, ticks } = axisRange(values, rain);
  const y = scale(lo, hi);
  const step = PW / Math.max(1, months.length);
  const barW = Math.min(30, step * 0.62);
  const base = y(Math.max(lo, 0));
  const current = active !== null ? months[active] : undefined;

  return (
    <figure className="chart" aria-labelledby={`${id}-title`}>
      <figcaption id={`${id}-title`} className="chart-title">
        {title}
      </figcaption>
      <div className="chart-key" aria-hidden="true">
        {bandsFor(variable).map((band) => (
          <span key={band.key}>
            <span className="swatch" style={{ background: band.color }} /> {band.label}
          </span>
        ))}
        <span>
          <span className="swatch swatch-tick" /> Normal
        </span>
      </div>
      <div className="chart-wrap">
        <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${title}. Every value is in the table below.`}>
          <YAxis ticks={ticks} y={y} units={units} />
          {months.map((m, i) => {
            const cx = M.left + step * i + step / 2;
            const band = m.status === "ok" ? bandOf(variable, m.departure) : null;
            const top = m.value !== null ? y(m.value) : base;
            const barTop = Math.min(top, base);
            const barH = Math.abs(base - top);
            return (
              <g
                key={m.start}
                tabIndex={0}
                role="button"
                aria-label={`${m.label}: ${m.status === "ok" ? `${formatValue(m.value, units)}, normal ${formatValue(m.normal, units)}` : "no figure"}`}
                onPointerEnter={() => setActive(i)}
                onPointerLeave={() => setActive(null)}
                onFocus={() => setActive(i)}
                onBlur={() => setActive(null)}
                className="chart-hit"
              >
                <rect x={cx - step / 2} y={M.top} width={step} height={PH} fill="transparent" />
                {m.status === "ok" && m.value !== null && rain ? (
                  <rect
                    x={cx - barW / 2}
                    y={barTop}
                    width={barW}
                    height={Math.max(barH, 1)}
                    rx={4}
                    fill={band?.color ?? "#d8d4e5"}
                    stroke={band?.key === "normal" ? "#c9c5d6" : "none"}
                  />
                ) : m.status === "ok" && m.value !== null ? (
                  // Temperature has no zero worth starting a bar at, so a bar's
                  // height would mislead: a stem from the normal to the value.
                  <g>
                    {m.normal !== null ? (
                      <line x1={cx} x2={cx} y1={y(m.normal)} y2={top} stroke={band?.color ?? "#8f8aa6"} strokeWidth={4} strokeLinecap="round" />
                    ) : null}
                    <circle cx={cx} cy={top} r={7} fill={band?.color ?? "#8f8aa6"} stroke={band?.key === "normal" ? "#8f8aa6" : "#ffffff"} strokeWidth={2} />
                  </g>
                ) : (
                  <text x={cx} y={base - 6} textAnchor="middle" className="chart-none">
                    –
                  </text>
                )}
                {m.normal !== null ? (
                  <line x1={cx - barW / 2 - 4} x2={cx + barW / 2 + 4} y1={y(m.normal)} y2={y(m.normal)} className="chart-normal" />
                ) : null}
                <text x={cx} y={H - M.bottom + 18} textAnchor="middle" className="chart-label">
                  {m.label.split(" ")[0]}
                </text>
              </g>
            );
          })}
        </svg>
        {current ? (
          <div className="chart-tooltip" role="status">
            <strong>{current.label}</strong>
            {current.status === "ok" ? (
              <>
                <span>
                  {formatValue(current.value, units)} · normal {formatValue(current.normal, units)}
                </span>
                <span>{formatDeparture(current.departure, departureUnits)}</span>
              </>
            ) : (
              <span>No figure: {current.reason}</span>
            )}
          </div>
        ) : null}
      </div>
      <details className="chart-table">
        <summary>Show the figures</summary>
        <table className="table">
          <thead>
            <tr>
              <th scope="col">Month</th>
              <th scope="col" className="num">
                Value
              </th>
              <th scope="col" className="num">
                Normal
              </th>
              <th scope="col">Against normal</th>
            </tr>
          </thead>
          <tbody>
            {months.map((m) => (
              <tr key={m.start}>
                <th scope="row">{m.label}</th>
                <td className="num">{formatValue(m.value, units)}</td>
                <td className="num">{formatValue(m.normal, units)}</td>
                <td>{m.status === "ok" ? formatDeparture(m.departure, departureUnits) : m.reason}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </figure>
  );
}

export function YearsChart({
  years,
  variable,
  units,
  title,
  highest,
  lowest,
}: {
  years: ProfileYear[];
  variable: string;
  units: string;
  title: string;
  highest: number | null;
  lowest: number | null;
}) {
  const id = useId();
  const [active, setActive] = useState<number | null>(null);
  const rain = variable === "precipitation";
  const { lo, hi, ticks } = axisRange(
    years.map((yv) => yv.value ?? NaN),
    rain,
  );
  const y = scale(lo, hi);
  const step = PW / Math.max(1, years.length);
  const barW = Math.max(3, Math.min(24, step * 0.62));
  const base = y(Math.max(lo, 0));
  const labelEvery = Math.ceil(years.length / 12);
  const current = active !== null ? years[active] : undefined;
  const points = years
    .map((yv, i) => (yv.value !== null ? `${M.left + step * i + step / 2},${y(yv.value)}` : null))
    .filter(Boolean)
    .join(" ");

  return (
    <figure className="chart" aria-labelledby={`${id}-title`}>
      <figcaption id={`${id}-title`} className="chart-title">
        {title}
      </figcaption>
      <div className="chart-wrap">
        <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${title}. Every value is in the table below.`}>
          <YAxis ticks={ticks} y={y} units={units} />
          {!rain ? <polyline points={points} className="chart-line" /> : null}
          {years.map((yv, i) => {
            const cx = M.left + step * i + step / 2;
            const extreme = yv.year === highest || yv.year === lowest;
            const top = yv.value !== null ? y(yv.value) : base;
            return (
              <g
                key={yv.year}
                tabIndex={0}
                role="button"
                aria-label={`${yv.year}: ${yv.value !== null ? formatValue(yv.value, units) : "no figure"}`}
                onPointerEnter={() => setActive(i)}
                onPointerLeave={() => setActive(null)}
                onFocus={() => setActive(i)}
                onBlur={() => setActive(null)}
                className="chart-hit"
              >
                <rect x={cx - step / 2} y={M.top} width={step} height={PH} fill="transparent" />
                {yv.value !== null ? (
                  rain ? (
                    <rect
                      x={cx - barW / 2}
                      y={top}
                      width={barW}
                      height={Math.max(base - top, 1)}
                      rx={Math.min(4, barW / 2)}
                      className={extreme ? "chart-bar chart-bar-emph" : "chart-bar"}
                    />
                  ) : (
                    <circle cx={cx} cy={top} r={extreme ? 5 : 3.5} className={extreme ? "chart-dot chart-dot-emph" : "chart-dot"} />
                  )
                ) : null}
                {extreme && yv.value !== null ? (
                  <text x={cx} y={top - 9} textAnchor="middle" className="chart-direct">
                    {yv.year === highest ? "▲" : "▼"} {yv.year}
                  </text>
                ) : null}
                {i % labelEvery === 0 ? (
                  <text x={cx} y={H - M.bottom + 18} textAnchor="middle" className="chart-label">
                    {yv.year}
                  </text>
                ) : null}
              </g>
            );
          })}
        </svg>
        {current ? (
          <div className="chart-tooltip" role="status">
            <strong>{current.year}</strong>
            <span>{current.value !== null ? formatValue(current.value, units) : `No figure: ${current.reason}`}</span>
          </div>
        ) : null}
      </div>
      <details className="chart-table">
        <summary>Show the figures</summary>
        <table className="table">
          <thead>
            <tr>
              <th scope="col">Year</th>
              <th scope="col" className="num">
                {rain ? "Total" : "Average"}
              </th>
            </tr>
          </thead>
          <tbody>
            {years.map((yv) => (
              <tr key={yv.year}>
                <th scope="row">{yv.year}</th>
                <td className="num">{yv.value !== null ? formatValue(yv.value, units) : yv.reason || "–"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </figure>
  );
}
