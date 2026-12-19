/**
 * One district's page (ADR 0043): its recent months against normal, every
 * complete year, and questions about it that the product answers as written.
 *
 * Every figure is a composed answer's. A district the product refuses gets the
 * refusal, word for word, and no figures.
 */
import { useEffect, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";

import { MonthsChart, YearsChart } from "../components/ExploreCharts";
import { IconArrowRight, IconDroplet, IconSparkle, IconThermometer } from "../components/icons";
import { Badge, ButtonLink, Card, Notice } from "../components/ui";
import { api, ApiError, type DistrictPage as Page, type ProfileSection } from "../lib/api";
import { extremes, formatDeparture, formatValue, isRain, MAP_NOTICE, UTC_NOTE } from "../lib/explore";

export function DistrictPage() {
  const location = useLocation();
  // The route is /districts/<state>/<district>; the id is both halves.
  const districtId = decodeURIComponent(location.pathname.replace(/^\/districts\//, "").replace(/\/$/, ""));
  const [page, setPage] = useState<Page | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [slow, setSlow] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    setPage(null);
    setError(null);
    setSlow(false);
    const timer = window.setTimeout(() => setSlow(true), 1500);
    api
      .exploreDistrict(districtId, controller.signal)
      .then(setPage)
      .catch((caught) => {
        if (controller.signal.aborted) return;
        setError(caught instanceof ApiError ? caught : new ApiError(0, "unknown", "could not load this district"));
      })
      .finally(() => window.clearTimeout(timer));
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [districtId]);

  if (error)
    return (
      <div className="district-page">
        <Crumbs />
        <Notice tone="stop" role="alert">
          {error.code === "district_not_found" ? "There is no district at this address." : error.message}{" "}
          <Link to="/explore">Back to the map</Link>
        </Notice>
      </div>
    );
  if (!page)
    return (
      <div className="district-page">
        <Crumbs />
        <div className="explore-loading" role="status">
          <span className="spinner" aria-hidden="true" />
          <div>
            <strong>Loading this district…</strong>
            {slow ? (
              <p className="muted">
                Building its page from about 80 verified answers. The first visit takes up to half a minute; after that
                it opens at once.
              </p>
            ) : null}
          </div>
        </div>
      </div>
    );

  const { district } = page;
  return (
    <div className="district-page">
      <Crumbs state={district.state} name={district.name} />
      <header className="district-header">
        <div>
          <p className="eyebrow">District of {district.state}</p>
          <h1>{district.name}</h1>
          <p className="muted">
            LGD code {district.lgd_code}
            {district.same_name_elsewhere.length
              ? ` · another district of this name is in ${district.same_name_elsewhere.join(" and ")}`
              : ""}
          </p>
        </div>
        <div className="district-header-badges">
          {district.answerable ? <Badge tone="ok">Answerable</Badge> : <Badge tone="warn">Refused</Badge>}
        </div>
      </header>

      {page.refusal ? (
        <Notice tone="warn" role="status">
          <strong>No figures for {district.name}.</strong> {page.refusal.message}
        </Notice>
      ) : null}

      {page.sections.map((section) => (
        <Section key={section.variable} section={section} />
      ))}

      {page.questions.length ? (
        <Card className="district-questions" aria-labelledby="district-questions-title">
          <h2 id="district-questions-title" className="section-title">
            Ask about {district.name}
          </h2>
          <p className="muted">Each of these has been checked: the app answers it as written.</p>
          <QuestionChips questions={page.questions} />
        </Card>
      ) : null}

      <p className="explore-notice">
        {UTC_NOTE} {MAP_NOTICE}
      </p>
    </div>
  );
}

function Crumbs({ state, name }: { state?: string; name?: string }) {
  return (
    <nav className="breadcrumb" aria-label="Breadcrumb">
      <Link to="/explore">Explore India</Link>
      {state ? (
        <>
          <span aria-hidden="true">/</span>
          <span>{state}</span>
        </>
      ) : null}
      {name ? (
        <>
          <span aria-hidden="true">/</span>
          <span aria-current="page">{name}</span>
        </>
      ) : null}
    </nav>
  );
}

function Section({ section }: { section: ProfileSection }) {
  const rain = isRain(section.variable);
  const words = extremes(section.variable);
  const latest = [...section.months].reverse().find((m) => m.status === "ok");
  const high = section.years.find((y) => y.year === section.highest_year);
  const low = section.years.find((y) => y.year === section.lowest_year);
  const answeredYears = section.years.filter((y) => y.status === "ok");
  const first = answeredYears[0]?.year;
  const last = answeredYears[answeredYears.length - 1]?.year;

  return (
    <Card className="district-section" aria-labelledby={`section-${section.variable}`}>
      <div className="district-section-head">
        <span className="district-section-icon" aria-hidden="true">
          {rain ? <IconDroplet size={20} /> : <IconThermometer size={20} />}
        </span>
        <h2 id={`section-${section.variable}`}>{section.variable_label}</h2>
      </div>

      <div className="stat-tiles">
        {latest ? (
          <div className="stat-tile">
            <span className="stat-label">Latest month · {latest.label}</span>
            <span className="stat-value">{formatValue(latest.value, section.units)}</span>
            <span className="stat-sub">{formatDeparture(latest.departure, section.departure_units)}</span>
          </div>
        ) : null}
        {high && high.value !== null ? (
          <div className="stat-tile">
            <span className="stat-label">
              {words.high} since {first}
            </span>
            <span className="stat-value">{high.year}</span>
            <span className="stat-sub">{formatValue(high.value, section.units)}</span>
          </div>
        ) : null}
        {low && low.value !== null ? (
          <div className="stat-tile">
            <span className="stat-label">
              {words.low} since {first}
            </span>
            <span className="stat-value">{low.year}</span>
            <span className="stat-sub">{formatValue(low.value, section.units)}</span>
          </div>
        ) : null}
      </div>

      {section.months.length ? (
        <MonthsChart
          months={section.months}
          variable={section.variable}
          units={section.units}
          departureUnits={section.departure_units}
          title={`${section.variable_label}, last ${section.months.length} months, against the ${section.baseline_label} normal for each month`}
        />
      ) : null}
      {section.years.length ? (
        <YearsChart
          years={section.years}
          variable={section.variable}
          units={section.units}
          title={`${rain ? "Total rainfall" : "Average temperature"} each year${first && last ? `, ${first}–${last}` : ""}`}
          highest={section.highest_year}
          lowest={section.lowest_year}
        />
      ) : null}
      {section.provenance.citable ? (
        <p className="muted small">
          Data: {section.provenance.title ? `${section.provenance.title}, ` : ""}
          {section.provenance.citable}
          {section.provenance.data_cutoff ? `; data to ${section.provenance.data_cutoff}` : ""}.
        </p>
      ) : null}
    </Card>
  );
}

function QuestionChips({ questions }: { questions: string[] }) {
  const navigate = useNavigate();
  return (
    <ul className="chips">
      {questions.map((question) => (
        <li key={question}>
          <button type="button" className="chip" onClick={() => navigate("/", { state: { question } })}>
            <IconSparkle size={16} />
            {question}
          </button>
        </li>
      ))}
      <li>
        <ButtonLink to="/explore" variant="link" size="sm">
          Back to the map <IconArrowRight size={14} />
        </ButtonLink>
      </li>
    </ul>
  );
}
