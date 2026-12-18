import { useWake } from "../lib/wake";
import { Button, Notice } from "./ui";

export function WakeBanner() {
  const { state, retry } = useWake();
  if (state === "waking") {
    return (
      <Notice tone="info" role="status">
        <p className="row">
          <span className="spinner" aria-hidden="true" />
          <strong>Waking up the server…</strong>
        </p>
        <p>
          earth-agent runs on free hosting that sleeps when nobody is using it. The first request can take up to a
          minute. You can type your question now - it will be sent as soon as the server is ready.
        </p>
      </Notice>
    );
  }
  if (state === "unreachable") {
    return (
      <Notice tone="stop" role="alert">
        <p>
          <strong>The server isn't answering.</strong> It may be at capacity or down for maintenance. Nothing you've
          typed is lost.
        </p>
        <div className="row">
          <Button variant="secondary" onClick={retry}>
            Try again
          </Button>
          <a href="/status">Service status</a>
        </div>
      </Notice>
    );
  }
  return null;
}
