/**
 * India's districts, each filled with the band its composed answer falls in
 * (ADR 0043).
 *
 * The drawing is tools/build_map_shapes.py's: simplified, projected outlines
 * in SVG units, never latitude and longitude. It is a separate chunk, loaded
 * only when a map is shown.
 *
 * The map is for seeing the pattern; it is not the only way in. Hovering a
 * district shows its figures and clicking selects it, but the same figures are
 * in the table beside the map and the district search, which are keyboard
 * reachable. 785 tab stops in an SVG would help nobody.
 */
import { useEffect, useMemo, useRef, useState, type PointerEvent } from "react";

import type { MapCell } from "../lib/api";
import { bandOf, formatDeparture, formatValue, shortReason } from "../lib/explore";

export interface Drawing {
  width: number;
  height: number;
  districts: { id: string; name: string; state: string; d: string }[];
  states: { state: string; d: string }[];
  country: string;
  attribution: string;
}

let drawingPromise: Promise<Drawing> | null = null;

/** The drawing, loaded once per page load. */
export function loadDrawing(): Promise<Drawing> {
  drawingPromise ??= import("../assets/india-districts.json").then((module) => module.default as unknown as Drawing);
  return drawingPromise;
}

export function useDrawing(): { drawing: Drawing | null; failed: boolean } {
  const [drawing, setDrawing] = useState<Drawing | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let live = true;
    loadDrawing()
      .then((d) => live && setDrawing(d))
      .catch(() => live && setFailed(true));
    return () => {
      live = false;
    };
  }, []);
  return { drawing, failed };
}

const NO_FIGURE = "url(#no-figure)";

export function IndiaMap({
  drawing,
  cells,
  variable,
  units,
  departureUnits,
  selectedId,
  onSelect,
  label,
}: {
  drawing: Drawing;
  cells: Map<string, MapCell>;
  variable: string;
  units: string;
  departureUnits: string;
  selectedId: string | null;
  onSelect: (id: string) => void;
  label: string;
}) {
  const wrapRef = useRef<HTMLDivElement>(null);
  const [hover, setHover] = useState<{ id: string; x: number; y: number } | null>(null);

  const fills = useMemo(() => {
    const out = new Map<string, string>();
    for (const district of drawing.districts) {
      const cell = cells.get(district.id);
      const band = cell && cell.status === "ok" ? bandOf(variable, cell.departure) : null;
      out.set(district.id, band ? band.color : NO_FIGURE);
    }
    return out;
  }, [drawing, cells, variable]);

  const selected = selectedId ? drawing.districts.find((d) => d.id === selectedId) : undefined;
  const hovered = hover ? cells.get(hover.id) : undefined;

  function onMove(event: PointerEvent<SVGSVGElement>) {
    const target = event.target as Element;
    const id = target.getAttribute("data-id");
    const box = wrapRef.current?.getBoundingClientRect();
    if (!id || !box) {
      setHover(null);
      return;
    }
    setHover({ id, x: event.clientX - box.left, y: event.clientY - box.top });
  }

  function onClick(event: PointerEvent<SVGSVGElement>) {
    const id = (event.target as Element).getAttribute("data-id");
    if (id) onSelect(id);
  }

  return (
    <div className="india-map" ref={wrapRef}>
      <svg
        viewBox={`0 0 ${drawing.width} ${drawing.height}`}
        role="img"
        aria-label={label}
        onPointerMove={onMove}
        onPointerLeave={() => setHover(null)}
        onPointerUp={onClick}
      >
        <defs>
          {/* No figure: a light hatch, so it can never be read as a band. */}
          <pattern id="no-figure" width="14" height="14" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
            <rect width="14" height="14" fill="#ffffff" />
            <line x1="0" y1="0" x2="0" y2="14" stroke="#c9c5d6" strokeWidth="5" />
          </pattern>
        </defs>
        <g className="map-districts">
          {drawing.districts.map((district) => (
            <path
              key={district.id}
              d={district.d}
              data-id={district.id}
              fill={fills.get(district.id)}
              className={hover?.id === district.id ? "is-hover" : undefined}
            />
          ))}
        </g>
        <g className="map-states" aria-hidden="true">
          {drawing.states.map((state) => (
            <path key={state.state} d={state.d} />
          ))}
        </g>
        <path className="map-country" d={drawing.country} aria-hidden="true" />
        {selected ? <path className="map-selected" d={selected.d} aria-hidden="true" /> : null}
      </svg>
      {hover && hovered ? (
        <div
          className="map-tooltip"
          role="presentation"
          style={{
            left: Math.min(hover.x + 14, (wrapRef.current?.clientWidth ?? 0) - 240),
            top: hover.y + 14,
          }}
        >
          <strong>{hovered.name}</strong>
          <span className="map-tooltip-state">{hovered.state}</span>
          {hovered.status === "ok" ? (
            <>
              <span>
                {formatValue(hovered.value, units)} · normal {formatValue(hovered.normal, units)}
              </span>
              <span className="map-tooltip-departure">{formatDeparture(hovered.departure, departureUnits)}</span>
            </>
          ) : (
            <span className="muted">{shortReason(hovered.status, hovered.code)}</span>
          )}
        </div>
      ) : null}
    </div>
  );
}
