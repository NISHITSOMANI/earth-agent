/**
 * Charts for an answer (P4-08): the period's own series, and an anomaly's
 * baseline years against the period being judged.
 *
 * Every plotted value is one the API sent - `chart_data`, `baseline_values`,
 * and the anomaly facts - exactly as the engine computed and display-rounded
 * it. Nothing here sums, averages or rescales a value (ADR 0010); the only
 * arithmetic is layout (pixel positions and axis tick spacing).
 *
 * Accessibility, per the data-viz method: one series per chart, so the title
 * names it and no legend is needed; the single hue passes the palette
 * validator on the light surface; baseline years are neutral context, not a
 * second series; every value is reachable without hovering through the table
 * beneath each chart; hover and keyboard focus show the same tooltip.
 */
import { useId, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";

import type { ChartPoint } from "../lib/api";

const W = 640;
const H = 240;
const M = { top: 16, right: 16, bottom: 32, left: 52 };
const PLOT_W = W - M.left - M.right;
const PLOT_H = H - M.top - M.bottom;

export function unitLabel(units: string): string {
  return units === "degC" ? "°C" : units;
}

/** Round, human tick values spanning [min, max] - layout only. */
export function niceTicks(min: number, max: number, count = 5): number[] {
  if (!Number.isFinite(min) || !Number.isFinite(max)) return [0];
  if (min === max) {
    const pad = Math.abs(min) > 0 ? Math.abs(min) * 0.1 : 1;
    return niceTicks(min - pad, max + pad, count);
  }
  const raw = (max - min) / Math.max(1, count - 1);
  const magnitude = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * magnitude).find((s) => s >= raw) ?? raw;
  const start = Math.floor(min / step) * step;
  const end = Math.ceil(max / step) * step;
  const ticks: number[] = [];
  for (let v = start; v <= end + step / 2; v += step) ticks.push(Number(v.toPrecision(12)));
  return ticks;
}

function formatTick(value: number): string {
  return Number.isInteger(value) ? String(value) : String(Number(value.toPrecision(6)));
}

function shortDate(iso: string): string {
  const date = new Date(`${iso}T00:00:00Z`);
  return date.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
}

function Tooltip({ x, y, lines }: { x: number; y: number; lines: [string, string] }) {
  // Positioned in SVG units, flipped left near the right edge.
  const flip = x > W - 170;
  return (
    <g transform={`translate(${flip ? x - 158 : x + 8}, ${Math.max(M.top, y - 44)})`} pointerEvents="none">
      <rect width="150" height="40" rx="4" className="viz-tooltip" />
      <text x="8" y="17" className="viz-tooltip-value">
        {lines[0]}
      </text>
      <text x="8" y="32" className="viz-tooltip-label">
        {lines[1]}
      </text>
    </g>
  );
}

function YAxis({ ticks, scale, units }: { ticks: number[]; scale: (v: number) => number; units: string }) {
  return (
    <g>
      {ticks.map((tick) => (
        <g key={tick}>
          <line x1={M.left} x2={W - M.right} y1={scale(tick)} y2={scale(tick)} className="viz-grid" />
          <text x={M.left - 8} y={scale(tick)} className="viz-axis" textAnchor="end" dominantBaseline="middle">
            {formatTick(tick)}
          </text>
        </g>
      ))}
      <text x={12} y={M.top + PLOT_H / 2} className="viz-axis" textAnchor="middle" transform={`rotate(-90 12 ${M.top + PLOT_H / 2})`}>
        {unitLabel(units)}
      </text>
    </g>
  );
}

/**
 * The period's own daily values. Rainfall is drawn as columns (each day's
 * total is its own amount); temperature as a line (a continuous level).
 * A day with no data is a gap, never a zero.
 */
export function SeriesChart({
  points,
  units,
  title,
  kind,
}: {
  points: ChartPoint[];
  units: string;
  title: string;
  kind: "bars" | "line";
}) {
  const titleId = useId();
  const [active, setActive] = useState<number | null>(null);
  const svgRef = useRef<SVGSVGElement>(null);

  const values = points.map((p) => p.value).filter((v): v is number => v !== null);
  const lo = kind === "bars" ? Math.min(0, ...values) : Math.min(...values);
  const hi = Math.max(...values, kind === "bars" ? 0 : -Infinity);
  const ticks = useMemo(() => niceTicks(lo, hi), [lo, hi]);
  const yMin = ticks[0] ?? 0;
  const yMax = ticks[ticks.length - 1] ?? 1;
  const y = (v: number) => M.top + PLOT_H - ((v - yMin) / (yMax - yMin || 1)) * PLOT_H;
  const n = points.length;
  const band = PLOT_W / Math.max(1, n);
  const x = (i: number) => M.left + band * i + band / 2;
  const barW = Math.max(1, Math.min(24, band - 2));

  if (values.length === 0) return <p className="muted">No daily values to plot for this period.</p>;

  const linePath = points
    .map((p, i) => (p.value === null ? null : `${x(i).toFixed(1)},${y(p.value).toFixed(1)}`))
    .reduce<string[]>((segments, point, i) => {
      if (point === null) return segments;
      const prevMissing = i === 0 || points[i - 1]?.value === null;
      segments.push(`${prevMissing ? "M" : "L"}${point}`);
      return segments;
    }, [])
    .join(" ");

  function locate(event: PointerEvent<SVGSVGElement>) {
    const svg = svgRef.current;
    if (!svg) return;
    const rect = svg.getBoundingClientRect();
    const sx = ((event.clientX - rect.left) / rect.width) * W;
    const index = Math.round((sx - M.left - band / 2) / band);
    setActive(Math.min(n - 1, Math.max(0, index)));
  }

  function onKey(event: KeyboardEvent<SVGSVGElement>) {
    if (event.key === "ArrowRight") setActive((a) => Math.min(n - 1, (a ?? -1) + 1));
    else if (event.key === "ArrowLeft") setActive((a) => Math.max(0, (a ?? n) - 1));
    else if (event.key === "Home") setActive(0);
    else if (event.key === "End") setActive(n - 1);
    else return;
    event.preventDefault();
  }

  const xLabels = n <= 1 ? [0] : [0, Math.floor((n - 1) / 2), n - 1];
  const activePoint = active !== null ? points[active] : undefined;

  return (
    <figure className="viz">
      <figcaption id={titleId} className="viz-title">
        {title}
      </figcaption>
      <svg
        ref={svgRef}
        viewBox={`0 0 ${W} ${H}`}
        role="img"
        aria-labelledby={titleId}
        aria-describedby={`${titleId}-hint`}
        tabIndex={0}
        className="viz-svg"
        onPointerMove={locate}
        onPointerLeave={() => setActive(null)}
        onFocus={() => setActive((a) => a ?? n - 1)}
        onBlur={() => setActive(null)}
        onKeyDown={onKey}
      >
        <YAxis ticks={ticks} scale={y} units={units} />
        {kind === "bars"
          ? points.map((p, i) =>
              p.value === null ? null : (
                <path
                  key={p.date}
                  className={`viz-bar${active === i ? " viz-bar-active" : ""}`}
                  d={columnPath(x(i) - barW / 2, y(Math.max(0, p.value)), barW, Math.abs(y(p.value) - y(0)))}
                />
              ),
            )
          : <path d={linePath} className="viz-line" />}
        <line x1={M.left} x2={W - M.right} y1={y(Math.max(yMin, 0))} y2={y(Math.max(yMin, 0))} className="viz-baseline" />
        {xLabels.map((i) => (
          <text key={i} x={x(i)} y={H - 10} className="viz-axis" textAnchor={i === 0 ? "start" : i === n - 1 ? "end" : "middle"}>
            {points[i] ? shortDate(points[i]!.date) : ""}
          </text>
        ))}
        {active !== null && activePoint ? (
          <g>
            <line x1={x(active)} x2={x(active)} y1={M.top} y2={M.top + PLOT_H} className="viz-crosshair" />
            {kind === "line" && activePoint.value !== null ? (
              <circle cx={x(active)} cy={y(activePoint.value)} r={4} className="viz-dot" />
            ) : null}
            <Tooltip
              x={x(active)}
              y={activePoint.value === null ? M.top + 20 : y(activePoint.value)}
              lines={[
                activePoint.value === null ? "No data" : `${activePoint.value} ${unitLabel(units)}`,
                shortDate(activePoint.date),
              ]}
            />
          </g>
        ) : null}
      </svg>
      <p id={`${titleId}-hint`} className="viz-hint muted">
        Hover or focus the chart and use the arrow keys to read each day. Every value is also in the table below.
      </p>
    </figure>
  );
}

/** A column with a 4px rounded data end and a square foot on the baseline. */
function columnPath(left: number, top: number, width: number, height: number): string {
  const r = Math.min(4, width / 2, height);
  const bottom = top + height;
  return [
    `M${left},${bottom}`,
    `L${left},${top + r}`,
    `Q${left},${top} ${left + r},${top}`,
    `L${left + width - r},${top}`,
    `Q${left + width},${top} ${left + width},${top + r}`,
    `L${left + width},${bottom}`,
    "Z",
  ].join(" ");
}

/**
 * An anomaly: each baseline year's value as a neutral column, the period
 * being judged as the one coloured column, and the normal as a dashed
 * reference line ending in its name and number.
 */
export function AnomalyChart({
  baselineValues,
  value,
  normal,
  units,
  periodLabel,
  title,
}: {
  baselineValues: Record<string, number | null>;
  value: number;
  normal: number;
  units: string;
  periodLabel: string;
  title: string;
}) {
  const titleId = useId();
  const [active, setActive] = useState<number | null>(null);
  const bars = [
    ...Object.entries(baselineValues)
      .sort(([a], [b]) => Number(a) - Number(b))
      .map(([year, v]) => ({ label: year, value: v, current: false })),
    { label: periodLabel, value, current: true },
  ];
  const values = bars.map((b) => b.value).filter((v): v is number => v !== null);
  const ticks = niceTicks(Math.min(0, ...values, normal), Math.max(0, ...values, normal));
  const yMin = ticks[0] ?? 0;
  const yMax = ticks[ticks.length - 1] ?? 1;
  const y = (v: number) => M.top + PLOT_H - ((v - yMin) / (yMax - yMin || 1)) * PLOT_H;
  const band = PLOT_W / bars.length;
  const barW = Math.min(24, band - 2);
  const cx = (i: number) => M.left + band * i + band / 2;
  const activeBar = active !== null ? bars[active] : undefined;

  return (
    <figure className="viz">
      <figcaption id={titleId} className="viz-title">
        {title}
      </figcaption>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-labelledby={titleId} className="viz-svg" onPointerLeave={() => setActive(null)}>
        <YAxis ticks={ticks} scale={y} units={units} />
        {bars.map((bar, i) =>
          bar.value === null ? null : (
            <g
              key={bar.label}
              tabIndex={0}
              role="img"
              aria-label={`${bar.label}: ${bar.value} ${unitLabel(units)}`}
              onPointerEnter={() => setActive(i)}
              onFocus={() => setActive(i)}
              onBlur={() => setActive(null)}
            >
              {/* Hit area: the whole band, bigger than the painted column. */}
              <rect x={M.left + band * i} y={M.top} width={band} height={PLOT_H} fill="transparent" />
              <path
                className={`${bar.current ? "viz-bar" : "viz-bar-context"}${active === i ? " viz-bar-active" : ""}`}
                d={columnPath(cx(i) - barW / 2, y(Math.max(0, bar.value)), barW, Math.abs(y(bar.value) - y(0)))}
              />
            </g>
          ),
        )}
        <line x1={M.left} x2={W - M.right} y1={y(0)} y2={y(0)} className="viz-baseline" />
        <line x1={M.left} x2={W - M.right} y1={y(normal)} y2={y(normal)} className="viz-reference" />
        {bars.length > 1 ? (
          <>
            <text x={cx(0)} y={H - 10} className="viz-axis" textAnchor="middle">
              {bars[0]!.label}
            </text>
            <text x={cx(bars.length - 2)} y={H - 10} className="viz-axis" textAnchor="middle">
              {bars[bars.length - 2]!.label}
            </text>
          </>
        ) : null}
        <text x={W - M.right} y={H - 10} className="viz-axis viz-axis-strong" textAnchor="end">
          This period
        </text>
        {active !== null && activeBar && activeBar.value !== null ? (
          <Tooltip x={cx(active)} y={y(activeBar.value)} lines={[`${activeBar.value} ${unitLabel(units)}`, activeBar.current ? "This period" : `Baseline ${activeBar.label}`]} />
        ) : null}
      </svg>
      {/* Two kinds of mark plus a reference line: a legend, outside the plot so
          the normal's name and number never collide with a column. */}
      <ul className="viz-legend">
        <li>
          <span className="viz-key viz-key-series" aria-hidden="true" /> This period ({periodLabel}): {value} {unitLabel(units)}
        </li>
        <li>
          <span className="viz-key viz-key-context" aria-hidden="true" /> Each baseline year, same calendar window
        </li>
        <li>
          <span className="viz-key viz-key-reference" aria-hidden="true" /> Normal (baseline mean): {normal} {unitLabel(units)}
        </li>
      </ul>
    </figure>
  );
}
