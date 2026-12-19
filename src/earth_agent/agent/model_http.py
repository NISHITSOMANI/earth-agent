"""How the agent's model clients reach an Ollama server, local or remote (ADR 0041).

Both model clients - the question rewriter (ADR 0037) and the report writer
(ADR 0038) - talk to Ollama's ``/api/chat``. Locally that is
``http://localhost:11434`` with no credentials. Online it is the project's own
model server (``deploy/model-server/``): Ollama behind a Caddy gateway that
answers only requests carrying its bearer token, over HTTPS.

One rule lives here so both clients keep it: **the token is never sent over
plain HTTP to anything but this machine.** A base URL of ``http://`` with a
remote host and a token set is a configuration mistake that would put the
secret on the wire in clear text; it is refused, the call is not made, and
the caller falls back exactly as it does when the server is down.
"""

from __future__ import annotations

from urllib.parse import urlparse

__all__ = ["InsecureModelURL", "auth_headers"]

_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


class InsecureModelURL(ValueError):
    """A token was configured for a remote server reached over plain HTTP."""


def auth_headers(base_url: str, api_key: str | None) -> dict[str, str]:
    """The headers a request to ``base_url`` should carry.

    Empty without a key. Raises :class:`InsecureModelURL` rather than send a
    key over unencrypted HTTP to a host other than this machine.
    """
    if not api_key:
        return {}
    parsed = urlparse(base_url)
    if parsed.scheme != "https" and (parsed.hostname or "") not in _LOCAL_HOSTS:
        raise InsecureModelURL(
            f"refusing to send the model server's token over {parsed.scheme or 'no scheme'}:// "
            f"to {parsed.hostname!r}; use an https:// URL"
        )
    return {"Authorization": f"Bearer {api_key}"}
