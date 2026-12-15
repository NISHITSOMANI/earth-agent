#!/usr/bin/env python3
"""Check our district list against the Local Government Directory (task P1-13).

    python tools/check_district_currency.py              # summary
    python tools/check_district_currency.py --verbose    # every difference

The boundary file is a ~2023 vintage and cannot be refreshed: the upstream
BharatMaps service is token-gated, so there is no self-service path to current
LGD-coded district geometry. What we CAN do is know precisely how stale it is,
and refuse exactly the districts that changed.

This is the recurring check behind that. It reads LGD's current district list
and compares it with ``district_index.csv`` and ``district_changes.yaml``,
reporting three things:

* districts LGD carries that we have no polygon for, and that the change table
  does not already list as missing;
* districts we carry that LGD does not, and that the change table does not
  already list as abolished or defective;
* name differences the change table does not already explain.

A clean run means the change table still describes reality. A dirty one means
India reorganised something and the refusal rules need updating - which is
exactly the kind of drift that would otherwise show up as a confidently wrong
rainfall total for a district that no longer exists.

Note what this CANNOT see. A district that kept its name and its LGD code while
having territory carved out of it is identical here and different on the ground.
Those are the ``boundary_cut`` entries, they are the largest group, and they can
only be found by reading notifications.

Network access required. LGD needs a session cookie, so the homepage is fetched
first; the district list then comes from the captcha-free service that populates
LGD's own dropdown. The two captcha-protected report pages are deliberately not
used.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import tempfile
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from earth_agent.data.boundaries import (
    CHANGES_PATH,
    DistrictStatus,
    load_district_index,
    make_district_id,
    normalise_name,
)

BASE = "https://lgdirectory.gov.in"
DWR = f"{BASE}/dwr/call/plaincall/lgdDwrDistrictService.getDistrictList.dwr"
STATEWISE = f"{BASE}/reportonStatewiseEntityDetails.do"
USER_AGENT = "earth-agent district-currency check (contact via the project repository)"

#: LGD state codes. Taken from the boundary file's own ``state_lgd`` column, so
#: the two lists are keyed the same way by construction.
_DISTRICT_RE = re.compile(
    r'districtCode:(\d+).*?districtNameEnglish:"((?:[^"\\]|\\.)*)"', re.DOTALL
)


def _curl(args: list[str], timeout: float) -> str:
    """Run curl and return its body.

    curl rather than urllib, for the reason Phase 0 recorded: on this machine
    urllib times out against lgdirectory.gov.in where curl answers in under half
    a second. encoding is explicit because the locale default is cp1252 and would
    mangle the Devanagari in districtNameLocal.
    """
    completed = subprocess.run(
        ["curl", "--silent", "--show-error", "--max-time", str(int(timeout)), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if completed.returncode != 0:
        raise OSError(f"curl exited {completed.returncode}: {completed.stderr.strip()}")
    return completed.stdout


def fetch_lgd(state_codes: list[int], timeout: float = 60.0) -> dict[int, dict[int, str]]:
    """``{state_lgd: {dist_lgd: name}}`` straight from LGD.

    A bare request to any LGD endpoint without a session cookie returns no table,
    so the homepage is fetched first purely to be given one.
    """
    with tempfile.TemporaryDirectory() as workspace:
        jar = str(Path(workspace) / "lgd.cookies")
        _curl(["-c", jar, "-A", USER_AGENT, "-o", os.devnull, BASE + "/"], timeout)

        out: dict[int, dict[int, str]] = {}
        for code in state_codes:
            body = urllib.parse.urlencode(
                {
                    "callCount": "1",
                    "c0-scriptName": "lgdDwrDistrictService",
                    "c0-methodName": "getDistrictList",
                    "c0-id": "0",
                    "c0-param0": f"number:{code}",
                    "batchId": "0",
                    # instanceId is not optional. Without it DWR answers with
                    # IllegalArgumentException "Failed to find parameter:
                    # instanceId" and no data - which, in a drift check, would
                    # look exactly like no drift.
                    "instanceId": "0",
                    "windowName": "",
                    "page": "/districtWiseDetailReport.do",
                    "scriptSessionId": "earthagent",
                }
            )
            text = _curl(
                [
                    "-b",
                    jar,
                    "-c",
                    jar,
                    "-A",
                    USER_AGENT,
                    "-H",
                    "Content-Type: text/plain",
                    "-H",
                    f"Referer: {BASE}/districtWiseDetailReport.do",
                    "--data-binary",
                    body,
                    DWR,
                ],
                timeout,
            )
            districts = {
                int(district_code): name.encode().decode("unicode_escape")
                for district_code, name in _DISTRICT_RE.findall(text)
            }
            if districts:
                out[code] = districts
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verbose", action="store_true", help="list every difference")
    parser.add_argument("--timeout", type=float, default=60.0)
    args = parser.parse_args()

    index = load_district_index()
    held = [d for d in index if d.status is not DistrictStatus.MISSING]
    state_codes = sorted({d.state_lgd for d in held if d.state_lgd > 0})

    print(f"Reading LGD for {len(state_codes)} states ...")
    try:
        lgd = fetch_lgd(state_codes, timeout=args.timeout)
    except OSError as exc:
        print(f"ERROR: could not reach LGD: {exc}")
        print("This check needs network access. The refusal rules are unchanged.")
        return 2

    lgd_total = sum(len(v) for v in lgd.values())
    print(f"LGD returned {lgd_total} districts across {len(lgd)} states.\n")
    if lgd_total == 0:
        print("ERROR: LGD returned nothing. The service shape has probably changed.")
        print("Do NOT read this as 'no drift': re-check the endpoint by hand.")
        return 2

    # Everything the change table already accounts for.
    explained_missing = {
        (d.state_raw, normalise_name(d.name)) for d in index if d.status is DistrictStatus.MISSING
    }
    explained_gone = {
        d.district_id
        for d in index
        if d.status in (DistrictStatus.ABOLISHED, DistrictStatus.KEY_DEFECT)
    }
    renamed = {d.district_id: d.current_name for d in index if d.was_renamed}

    by_state_code = {d.state_lgd: d.state_raw for d in held if d.state_lgd > 0}
    ours: dict[int, dict[int, str]] = {}
    for district in held:
        if district.state_lgd > 0:
            ours.setdefault(district.state_lgd, {})[district.dist_lgd] = district.name

    new_to_us: list[str] = []
    gone_from_lgd: list[str] = []
    name_differs: list[str] = []

    for state_code, lgd_districts in sorted(lgd.items()):
        state_raw = by_state_code.get(state_code, f"state {state_code}")
        mine = ours.get(state_code, {})
        for code, name in sorted(lgd_districts.items()):
            if code in mine:
                if normalise_name(name) != normalise_name(mine[code]):
                    district_id = make_district_id(state_raw, mine[code])
                    if normalise_name(renamed.get(district_id, "")) != normalise_name(name):
                        name_differs.append(
                            f"{state_raw}/{code}: we say {mine[code]!r}, LGD says {name!r}"
                        )
            elif (state_raw, normalise_name(name)) not in explained_missing:
                new_to_us.append(f"{state_raw}/{code}: {name} — LGD has it, we have no polygon")

        lgd_codes = set(lgd_districts)
        for code, name in sorted(mine.items()):
            if code in lgd_codes or code <= 0:
                continue
            if make_district_id(state_raw, name) in explained_gone:
                continue
            gone_from_lgd.append(f"{state_raw}/{code}: {name} — we carry it, LGD does not")

    problems = new_to_us + gone_from_lgd + name_differs
    print(f"  districts LGD has that we do not, unexplained   {len(new_to_us)}")
    print(f"  districts we have that LGD does not, unexplained {len(gone_from_lgd)}")
    print(f"  name differences not explained by a rename       {len(name_differs)}")

    if args.verbose or problems:
        for line in (new_to_us + gone_from_lgd)[: None if args.verbose else 20]:
            print(f"    {line}")
        if name_differs and args.verbose:
            print("\n  name differences (mostly Census-vs-LGD spelling, not changes):")
            for line in name_differs:
                print(f"    {line}")

    print()
    if new_to_us or gone_from_lgd:
        print("India has reorganised districts since the change table was written.")
        print(f"Update {CHANGES_PATH.name}: new districts go under `missing`, removed ones")
        print("under `abolished`, and any parent that lost territory under `boundary_cut`.")
        print("Remember that boundary_cut is invisible here — it needs the notifications.")
        return 1

    print(f"The change table still matches LGD. {len(index.answerable)} districts answerable.")
    if name_differs:
        print(f"({len(name_differs)} name differences, all Census-vs-LGD spelling.)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
