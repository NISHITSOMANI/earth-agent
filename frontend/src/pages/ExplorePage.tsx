/**
 * Explore India: every district's rainfall or temperature for a month or a
 * monsoon, against its own normal, on a map and in a table (ADR 0043).
 *
 * Each district's figures are its composed answer's, exactly as a typed
 * question would get them: same refusals, same verifier, same number guard.
 * No AI is involved. The choice of map lives in the address bar, so a map can
 * be shared as a link.
 */
import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";

import { IconArrowRight, IconInfo, IconSearch } from "../components/icons";
import { IndiaMap, useDrawing } from "../components/IndiaMap";
import { Badge, Button, ButtonLink, Card, Notice, PageHeader, Select, Spinner } from "../components/ui";
import {
  api,
  ApiError,
  type DistrictName,
  type ExploreKind,
  type ExploreOptions,
  type MapCell,
  type MapLayer,
} from "../lib/api";
import {
  bandOf,
  bandsFor,
  formatDeparture,
  formatValue,
  isRain,
  MAP_NOTICE,
  MONTHS,
  shortReason,
  UTC_NOTE,
} from "../lib/explore";

interface Choice {
  variable: string;
  kind: ExploreKind;
  year: number;
  month: number;
}

const TABLE_PAGE = 40;

/** The map the address asks for, filled in from the newest data where it is silent. */
function choiceFrom(params: URLSearchParams, options: ExploreOptions): Choice {
  const fallback = options.variables[0]!;
  const variable = options.variables.find((v) => v.value === params.get("variable")) ?? fallback;
  const kind: ExploreKind = params.get("kind") === "month" ? "month" : params.get("kind") === "monsoon" ? "monsoon" : "monsoon";
  const lastYear = kind === "month" ? variable.last_month.year : variable.last_monsoon;
  const askedYear = Number(params.get("year"));
  const year =
    Number.isInteger(askedYear) && askedYear >= variable.first_year && askedYear <= lastYear ? askedYear : lastYear;
  const askedMonth = Number(params.get("month"));
  const maxMonth = year === variable.last_month.year ? variable.last_month.month : 12;
  const month =
    Number.isInteger(askedMonth) && askedMonth >= 1 && askedMonth <= maxMonth ? askedMonth : maxMonth;
  return { variable: variable.value, kind, year, month };
}

export function ExplorePage() {
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const [options, setOptions] = useState<ExploreOptions | null>(null);
  const [optionsError, setOptionsError] = useState<string | null>(null);
  const [layer, setLayer] = useState<MapLayer | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [names, setNames] = useState<DistrictName[]>([]);
  const { drawing, failed: drawingFailed } = useDrawing();

  useEffect(() => {
    const controller = new AbortController();
    api
      .exploreOptions(controller.signal)
      .then(setOptions)
      .catch((caught) => {
        if (controller.signal.aborted) return;
        setOptionsError(caught instanceof ApiError ? caught.message : "could not load the explorer");
      });
    api
      .exploreDistricts()
      .then((r) => setNames(r.districts))
      .catch(() => undefined);
    return () => controller.abort();
  }, []);

  const choice = options ? choiceFrom(params, options) : null;
  const choiceKey = choice ? `${choice.variable}|${choice.kind}|${choice.year}|${choice.month}` : "";

  useEffect(() => {
    if (!choice) return;
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    api
      .exploreMap(
        { variable: choice.variable, kind: choice.kind, year: choice.year, month: choice.kind === "month" ? choice.month : null },
        controller.signal,
      )
      .then((next) => {
        setLayer(next);
        setLoading(false);
      })
      .catch((caught) => {
        if (controller.signal.aborted) return;
        setError(caught instanceof ApiError ? caught : new ApiError(0, "unknown", "could not load this map"));
        setLayer(null);
        setLoading(false);
      });
    return () => controller.abort();
    // choiceKey stands for choice: a new object each render, the same map.
  }, [choiceKey]);

  const cells = useMemo(() => new Map((layer?.districts ?? []).map((c) => [c.district_id, c])), [layer]);
  const selected = selectedId ? cells.get(selectedId) ?? null : null;

  function update(next: Partial<Choice>) {
    if (!choice) return;
    const merged = { ...choice, ...next };
    const query: Record<string, string> = { variable: merged.variable, kind: merged.kind, year: String(merged.year) };
    if (merged.kind === "month") query.month = String(merged.month);
    setParams(query, { replace: false });
  }

  if (optionsError)
    return (
      <Notice tone="stop" role="alert">
        {optionsError}
      </Notice>
    );
  if (!options || !choice) return <Spinner label="Loading the explorer…" />;

  const variable = options.variables.find((v) => v.value === choice.variable)!;
  const lastYear = choice.kind === "month" ? variable.last_month.year : variable.last_monsoon;
  const years = [];
  for (let y = lastYear; y >= variable.first_year; y--) years.push(String(y));
  const maxMonth = choice.year === variable.last_month.year ? variable.last_month.month : 12;
  const rain = isRain(choice.variable);
  const periodLabel = choice.kind === "month" ? `${MONTHS[choice.month - 1]} ${choice.year}` : `the ${choice.year} monsoon`;

  return (
    <div className="explore-page">
      <PageHeader
        eyebrow="Explore India"
        title={`${variable.label} in ${periodLabel}, against normal`}
        description="Every district's figure is the same verified answer you would get by asking about it: computed from NASA data by tested code, checked before it is shown. No AI is involved in this map."
        actions={<DistrictSearch names={names} onPick={(id) => navigate(`/districts/${id}`)} />}
      />

      <Card className="explore-controls" aria-label="Choose a map">
        <Select
          label="What"
          value={choice.variable}
          options={options.variables.map((v) => ({ value: v.value, label: v.label }))}
          onChange={(value) => update({ variable: value })}
        />
        <div className="segmented" role="group" aria-label="Period">
          {(["monsoon", "month"] as const).map((kind) => (
            <button
              key={kind}
              type="button"
              className="segmented-option"
              aria-pressed={choice.kind === kind}
              onClick={() => update({ kind })}
            >
              {kind === "monsoon" ? "Monsoon (Jun–Sep)" : "Month"}
            </button>
          ))}
        </div>
        <Select label="Year" value={String(choice.year)} options={years.map((y) => ({ value: y, label: y }))} onChange={(value) => update({ year: Number(value) })} />
        {choice.kind === "month" ? (
          <Select
            label="Month"
            value={String(choice.month)}
            options={MONTHS.slice(0, maxMonth).map((name, i) => ({ value: String(i + 1), label: name }))}
            onChange={(value) => update({ month: Number(value) })}
          />
        ) : null}
      </Card>

      {error ? (
        <Notice tone={error.code === "rate_limited" || error.code === "at_capacity" ? "warn" : "stop"} role="alert">
          <strong>No map for {periodLabel}.</strong> {error.message}
        </Notice>
      ) : null}

      <div className="explore-grid">
        <Card className="explore-map-card" aria-label="Map">
          {loading ? (
            <div className="explore-loading" role="status">
              <span className="spinner" aria-hidden="true" />
              <div>
                <strong>Building the map for {periodLabel}…</strong>
                <p className="muted">
                  One verified answer for each of about 800 districts. The first visit to a map takes up to a
                  minute; after that it opens at once.
                </p>
              </div>
            </div>
          ) : null}
          {drawingFailed ? <Notice tone="stop">The map drawing could not be loaded; the table below has every figure.</Notice> : null}
          {drawing && layer && !loading ? (
            <>
              <IndiaMap
                drawing={drawing}
                cells={cells}
                variable={layer.variable}
                units={layer.units}
                departureUnits={layer.departure_units}
                selectedId={selectedId}
                onSelect={setSelectedId}
                label={`Map of India's districts, coloured by how far ${layer.variable_label.toLowerCase()} in ${layer.period.label} was from normal. The same figures are in the table below.`}
              />
              <Legend layer={layer} />
            </>
          ) : null}
        </Card>

        <aside className="explore-side">
          {selected && layer ? (
            <DistrictPanel cell={selected} layer={layer} onClose={() => setSelectedId(null)} />
          ) : (
            <Card className="explore-hint">
              <IconInfo size={20} />
              <p>
                Hover over a district to see its figures, or click it for the full answer. Search above to open a
                district's own page.
              </p>
            </Card>
          )}
          {layer ? <AboutMap layer={layer} /> : null}
        </aside>
      </div>

      {layer && !loading ? (
        <DistrictTable layer={layer} onSelect={(id) => setSelectedId(id)} selectedId={selectedId} />
      ) : null}

      <p className="explore-notice">
        {rain ? `${UTC_NOTE} ` : ""}
        {MAP_NOTICE}
      </p>
    </div>
  );
}

function Legend({ layer }: { layer: MapLayer }) {
  const bands = bandsFor(layer.variable);
  const counts = new Map<string, number>();
  let none = 0;
  for (const cell of layer.districts) {
    const band = cell.status === "ok" ? bandOf(layer.variable, cell.departure) : null;
    if (band) counts.set(band.key, (counts.get(band.key) ?? 0) + 1);
    else none += 1;
  }
  return (
    <div className="map-legend" aria-label="Legend">
      <p className="map-legend-title">
        {isRain(layer.variable) ? "Rainfall against normal (IMD categories)" : "Temperature against normal"}
      </p>
      <ul>
        {bands.map((band) => (
          <li key={band.key}>
            <span className="swatch" style={{ background: band.color }} aria-hidden="true" />
            {band.label}
            <span className="map-legend-count">{counts.get(band.key) ?? 0} districts</span>
          </li>
        ))}
        <li>
          <span className="swatch swatch-none" aria-hidden="true" />
          No figure (refused or withheld)
          <span className="map-legend-count">{none} districts</span>
        </li>
      </ul>
    </div>
  );
}

function DistrictPanel({ cell, layer, onClose }: { cell: MapCell; layer: MapLayer; onClose: () => void }) {
  const band = cell.status === "ok" ? bandOf(layer.variable, cell.departure) : null;
  return (
    <Card className="district-panel" aria-label={`${cell.name}, ${cell.state}`}>
      <div className="district-panel-head">
        <div>
          <h2>{cell.name}</h2>
          <p className="muted">{cell.state}</p>
        </div>
        <Button variant="ghost" size="sm" onClick={onClose} aria-label="Close">
          ×
        </Button>
      </div>
      {cell.status === "ok" ? (
        <>
          {band ? (
            <span className="band-chip" style={{ background: band.color, color: band.ink }}>
              {band.label}
            </span>
          ) : null}
          <dl className="district-panel-figures">
            <div>
              <dt>{layer.period.label}</dt>
              <dd>{formatValue(cell.value, layer.units)}</dd>
            </div>
            <div>
              <dt>Normal ({layer.baseline.label})</dt>
              <dd>{formatValue(cell.normal, layer.units)}</dd>
            </div>
            <div>
              <dt>Departure</dt>
              <dd>{formatDeparture(cell.departure, layer.departure_units)}</dd>
            </div>
          </dl>
          <p className="district-panel-prose">
            <span className="question-label">The answer, as written</span>
            {cell.prose}
          </p>
          <p className="muted small">Confidence: {cell.confidence}</p>
        </>
      ) : (
        <Notice tone={cell.status === "refused" ? "warn" : "stop"}>
          <strong>{shortReason(cell.status, cell.code)}.</strong> {cell.reason}
        </Notice>
      )}
      <ButtonLink to={`/districts/${cell.district_id}`} variant="secondary" size="sm">
        Open {cell.name}'s page
        <IconArrowRight size={16} />
      </ButtonLink>
    </Card>
  );
}

function AboutMap({ layer }: { layer: MapLayer }) {
  const provenance = layer.provenance;
  return (
    <Card className="about-map">
      <h2 className="section-title">About this map</h2>
      <ul>
        <li>
          <strong>Normal:</strong> the {layer.baseline.label} average for the same period
          {layer.baseline.kind === "trailing" ? " (the ten years before; the rainfall record here starts in 2012)" : " (reference period)"}.
        </li>
        <li>
          <strong>Districts answered:</strong> {layer.counts.ok}; refused {layer.counts.refused} (boundary changed since our
          boundary data); withheld {layer.counts.no_number} (failed a check).
        </li>
        {provenance.citable ? (
          <li>
            <strong>Data:</strong> {provenance.title ? `${provenance.title}, ` : ""}
            {provenance.citable}
            {provenance.data_cutoff ? `; data to ${provenance.data_cutoff}` : ""}.
          </li>
        ) : null}
        <li>
          <strong>Built:</strong> {layer.computed_on}
          {layer.seconds ? `, in ${Math.round(layer.seconds)} s` : ""}.
        </li>
      </ul>
    </Card>
  );
}

type SortKey = "departure-desc" | "departure-asc" | "name";

function DistrictTable({
  layer,
  onSelect,
  selectedId,
}: {
  layer: MapLayer;
  onSelect: (id: string) => void;
  selectedId: string | null;
}) {
  const [query, setQuery] = useState("");
  const [state, setState] = useState("all");
  const [sort, setSort] = useState<SortKey>("departure-desc");
  const [shown, setShown] = useState(TABLE_PAGE);
  const states = useMemo(() => [...new Set(layer.districts.map((c) => c.state))].sort(), [layer]);

  const rows = useMemo(() => {
    const q = query.trim().toLowerCase();
    const picked = layer.districts.filter(
      (c) => (state === "all" || c.state === state) && (!q || c.name.toLowerCase().includes(q)),
    );
    const known = (c: MapCell) => (c.status === "ok" && c.departure !== null ? c.departure : null);
    return picked.sort((a, b) => {
      if (sort === "name") return a.name.localeCompare(b.name);
      const da = known(a);
      const db = known(b);
      if (da === null && db === null) return a.name.localeCompare(b.name);
      if (da === null) return 1;
      if (db === null) return -1;
      return sort === "departure-desc" ? db - da : da - db;
    });
  }, [layer, query, state, sort]);

  const rain = isRain(layer.variable);
  return (
    <Card className="district-table-card" aria-labelledby="district-table-title">
      <div className="district-table-head">
        <h2 id="district-table-title" className="section-title">
          Every district, {layer.period.label}
        </h2>
        <div className="district-table-filters">
          <label className="search-field">
            <IconSearch size={16} />
            <span className="visually-hidden">Filter districts by name</span>
            <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Filter by name" />
          </label>
          <Select
            label="State"
            value={state}
            options={[{ value: "all", label: "All states" }, ...states.map((s) => ({ value: s, label: s }))]}
            onChange={setState}
          />
          <Select
            label="Sort"
            value={sort}
            options={[
              { value: "departure-desc", label: rain ? "Wettest first" : "Warmest first" },
              { value: "departure-asc", label: rain ? "Driest first" : "Coolest first" },
              { value: "name", label: "Name" },
            ]}
            onChange={(v) => setSort(v as SortKey)}
          />
        </div>
      </div>
      <div className="table-scroll">
        <table className="table">
          <caption className="visually-hidden">
            {layer.variable_label} in {layer.period.label} against the {layer.baseline.label} normal, by district
          </caption>
          <thead>
            <tr>
              <th scope="col">District</th>
              <th scope="col">State</th>
              <th scope="col" className="num">
                {layer.period.label}
              </th>
              <th scope="col" className="num">
                Normal
              </th>
              <th scope="col">Against normal</th>
            </tr>
          </thead>
          <tbody>
            {rows.slice(0, shown).map((cell) => {
              const band = cell.status === "ok" ? bandOf(layer.variable, cell.departure) : null;
              return (
                <tr key={cell.district_id} className={cell.district_id === selectedId ? "is-selected" : undefined}>
                  <th scope="row">
                    <button type="button" className="link-button" onClick={() => onSelect(cell.district_id)}>
                      {cell.name}
                    </button>
                  </th>
                  <td>{cell.state}</td>
                  <td className="num">{cell.status === "ok" ? formatValue(cell.value, layer.units) : "–"}</td>
                  <td className="num">{cell.status === "ok" ? formatValue(cell.normal, layer.units) : "–"}</td>
                  <td>
                    {cell.status === "ok" ? (
                      <span className="departure">
                        {band ? <span className="swatch" style={{ background: band.color }} aria-hidden="true" /> : null}
                        {formatDeparture(cell.departure, layer.departure_units)}
                      </span>
                    ) : (
                      <span className="muted">{shortReason(cell.status, cell.code)}</span>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <div className="district-table-foot">
        <span className="muted">
          Showing {Math.min(shown, rows.length)} of {rows.length} districts
        </span>
        {shown < rows.length ? (
          <Button variant="secondary" size="sm" onClick={() => setShown(rows.length)}>
            Show all
          </Button>
        ) : null}
      </div>
    </Card>
  );
}

/** Find a district by name and open its page. A native input with a list of matches. */
function DistrictSearch({ names, onPick }: { names: DistrictName[]; onPick: (id: string) => void }) {
  const [text, setText] = useState("");
  const matches = useMemo(() => {
    const q = text.trim().toLowerCase();
    if (q.length < 2) return [];
    return names.filter((d) => d.name.toLowerCase().startsWith(q)).slice(0, 8);
  }, [names, text]);
  return (
    <div className="district-search">
      <label className="search-field">
        <IconSearch size={16} />
        <span className="visually-hidden">Find a district</span>
        <input
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="Find a district…"
          aria-describedby="district-search-hint"
          onKeyDown={(e) => {
            if (e.key === "Enter" && matches[0]) onPick(matches[0].district_id);
          }}
        />
      </label>
      <span id="district-search-hint" className="visually-hidden">
        Type at least two letters; matching districts are listed below.
      </span>
      {matches.length ? (
        <ul className="district-search-results" aria-label="Matching districts">
          {matches.map((d) => (
            <li key={d.district_id}>
              <Link to={`/districts/${d.district_id}`}>
                {d.name} <span className="muted">· {d.state}</span>
                {!d.answerable ? <Badge tone="warn">refused</Badge> : null}
              </Link>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}
