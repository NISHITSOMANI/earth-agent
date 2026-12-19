#!/usr/bin/env python3
"""Pre-build the explorer's newest maps into the shared cache (ADR 0043).

    python tools/warm_explorer.py

Run nightly after tools/update.py and tools/publish_store.py. Builds the newest
month and monsoon map for every variable that is not already built from the
store as it now stands, and writes them to the same database the web app reads
(``EARTH_AGENT_API_DATABASE_URL``), so readers open them instantly and the
work is done here rather than on free hosting's CPU budget.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def main() -> int:
    from earth_agent.api.db import Database
    from earth_agent.api.explore import warm_maps
    from earth_agent.api.settings import ApiSettings

    settings = ApiSettings()
    started = time.time()
    print("Warming the explorer's newest maps...")
    built = warm_maps(Database(settings.database_url))
    print(f"=== built {len(built)} map(s) in {time.time() - started:.0f}s ===")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
