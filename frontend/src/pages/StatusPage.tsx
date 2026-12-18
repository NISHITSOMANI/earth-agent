import { useCallback, useEffect, useState } from "react";

import { IconRefresh } from "../components/icons";
import { Badge, Button, Card, Notice, PageHeader, Spinner } from "../components/ui";
import { api, ApiError, type ProductFreshness, type ServiceStatus } from "../lib/api";

const TONE: Record<ProductFreshness["status"], "ok" | "warn" | "stop" | "info"> = {
  current: "ok",
  complete: "info",
  lagging: "warn",
  stale: "stop",
  unknown: "stop",
};

const PRODUCT_NAMES: Record<string, string> = {
  GPM_3IMERGDL: "Rainfall - GPM IMERG Late (daily)",
  M2SDNXSLV: "Temperature - MERRA-2 (daily)",
};

/**
 * P4-12's status page: is the service up, how long did it take to answer,
 * and how current is the data - as the freshness monitor last recorded it,
 * stale or not. "Unknown" is shown as a problem, never as fine.
 */
export function StatusPage() {
  const [status, setStatus] = useState<ServiceStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [elapsed, setElapsed] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    const started = performance.now();
    try {
      setStatus(await api.status());
      setElapsed(Math.round(performance.now() - started));
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "the server did not answer");
      setStatus(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <section className="status-page">
      <PageHeader
        title="Service status"
        description="Whether the service is up, how quickly it answered, and how current the NASA data it holds is."
        actions={
          <Button variant="secondary" onClick={() => void load()} disabled={loading}>
            <IconRefresh size={18} /> Check again
          </Button>
        }
      />
      {loading && !status ? <Spinner label="Checking the server (it may be waking up)…" /> : null}
      {error ? (
        <Notice tone="stop" role="alert">
          <p>
            <strong>The server is not answering:</strong> {error}
          </p>
          <Button variant="secondary" onClick={() => void load()}>
            Check again
          </Button>
        </Notice>
      ) : null}
      {status ? (
        <>
          <Card aria-label="Service">
            <h2>Service</h2>
            <p className="row">
              <Badge tone={status.status === "ok" ? "ok" : "stop"}>{status.status === "ok" ? "Up" : status.status}</Badge>
              {elapsed !== null ? <span className="muted">answered in {elapsed} ms</span> : null}
            </p>
            <table className="table">
              <tbody>
                <tr>
                  <th scope="row">Version</th>
                  <td>{status.version}</td>
                </tr>
                <tr>
                  <th scope="row">Environment</th>
                  <td>{status.environment}</td>
                </tr>
                <tr>
                  <th scope="row">Running since</th>
                  <td>
                    {new Date(status.started_at).toLocaleString()}{" "}
                    <span className="muted">
                      ({status.uptime_s < 5 ? "just woke up" : `${Math.round(status.uptime_s / 60)} min`})
                    </span>
                  </td>
                </tr>
                <tr>
                  <th scope="row">Data store</th>
                  <td>{status.store_present ? "present" : "missing - questions cannot be answered"}</td>
                </tr>
              </tbody>
            </table>
          </Card>
          <Card aria-label="Data freshness">
            <h2>How current the data is</h2>
            <table className="table">
              <thead>
                <tr>
                  <th scope="col">Dataset</th>
                  <th scope="col">Status</th>
                  <th scope="col">Newest day held</th>
                  <th scope="col">Should have</th>
                </tr>
              </thead>
              <tbody>
                {status.data.map((product) => (
                  <tr key={product.product}>
                    <td>{PRODUCT_NAMES[product.product] ?? product.product}</td>
                    <td>
                      <Badge tone={TONE[product.status] ?? "stop"}>{product.status}</Badge>
                    </td>
                    <td>{product.latest_day ?? "-"}</td>
                    <td>{product.expected_latest_day ?? "-"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <ul className="muted status-notes">
              {status.data.map((product) => (
                <li key={product.product}>
                  {product.product}: {product.message}
                  {product.checked_at ? ` (checked ${new Date(product.checked_at).toLocaleString()})` : ""}
                </li>
              ))}
            </ul>
          </Card>
        </>
      ) : null}
    </section>
  );
}
