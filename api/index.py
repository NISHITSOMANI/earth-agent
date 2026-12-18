"""Vercel entry point: the FastAPI app as one Python function (P4-13, ADR 0035).

Vercel serves every file under ``api/`` as a function and looks for an ASGI
``app`` in it. Everything real lives in ``earth_agent.api``; this file only
puts ``src/`` on the path and gives the data layer somewhere writable to cache
the store: the function has a 225 MB limit and the store does not fit in it,
so ``EARTH_AGENT_STORE_URL`` (set in the Vercel project) points at the
published release and each file is fetched on first use, SHA-256 verified,
into ``/tmp`` - the only writable directory on the host (ADR 0036).
"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("EARTH_AGENT_DATA_DIR", "/tmp/earth-agent-data")
# pyproject.toml is not uploaded (see .vercelignore), so the repository-root
# lookup cannot use it as a marker; name the registry's location outright.
os.environ.setdefault(
    "EARTH_AGENT_REGISTRY_DIR", str(ROOT / "src" / "earth_agent" / "registry" / "products")
)

from earth_agent.api.app import create_app  # noqa: E402

app = create_app()
