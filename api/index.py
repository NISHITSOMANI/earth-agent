"""Vercel entry point: the FastAPI app as one Python function (P4-13, ADR 0035).

Vercel serves every file under ``api/`` as a function and looks for an ASGI
``app`` in it. Everything real lives in ``earth_agent.api``; this file only
puts ``src/`` on the path and points the data layer at the store bundled with
the deployment (``data/derived`` - the two served products' Parquet, and
nothing else: no boundary geometry ever ships, per ADR 0012).
"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("EARTH_AGENT_DATA_DIR", str(ROOT / "data"))

from earth_agent.api.app import create_app  # noqa: E402

app = create_app()
