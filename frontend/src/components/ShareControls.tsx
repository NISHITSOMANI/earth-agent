import { useState } from "react";

import { api, ApiError } from "../lib/api";
import { Button, Notice } from "./ui";

/** Owner-only: make an answer public at a random link, copy it, or take it back (P4-11). */
export function ShareControls({ answerId, initialSlug = null }: { answerId: string; initialSlug?: string | null }) {
  const [slug, setSlug] = useState<string | null>(initialSlug);
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const url = slug ? `${window.location.origin}/a/${slug}` : null;

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "that did not work; please try again");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="share stack">
      {url ? (
        <>
          <p>
            Anyone with this link can read this answer, its sources and its citation - not your account or your
            other questions:
          </p>
          <p>
            <a href={url}>{url}</a>
          </p>
          <div className="row">
            <Button
              variant="secondary"
              onClick={async () => {
                try {
                  await navigator.clipboard.writeText(url);
                  setCopied(true);
                } catch {
                  setError("copy failed - select the link above instead");
                }
              }}
            >
              {copied ? "Link copied" : "Copy link"}
            </Button>
            <Button variant="link" disabled={busy} onClick={() => run(async () => { await api.unshare(answerId); setSlug(null); setCopied(false); })}>
              Stop sharing
            </Button>
          </div>
        </>
      ) : (
        <Button variant="secondary" disabled={busy} onClick={() => run(async () => setSlug((await api.share(answerId)).share_slug))}>
          Share a read-only link
        </Button>
      )}
      {error ? (
        <Notice tone="stop" role="alert">
          {error}
        </Notice>
      ) : null}
    </div>
  );
}
