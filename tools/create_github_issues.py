#!/usr/bin/env python3
"""Mirror ``IMPLEMENTATION-PLAN.md`` into GitHub labels, milestones and issues.

Dry run by default: it parses the plan, reports integrity problems and prints
what it would create. Nothing touches GitHub until you pass ``--apply``.

    python tools/create_github_issues.py                          # validate + preview
    python tools/create_github_issues.py --repo OWNER/NAME --apply

Re-running with ``--apply`` is safe: issues whose title already exists are
skipped, so the plan and the tracker converge rather than duplicating.

Requires the GitHub CLI (``gh``), authenticated with ``gh auth login``.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

# Task titles contain characters (>=, en dashes) that Windows' default cp1252
# console encoding cannot represent. CI runs on Linux under UTF-8 and never sees
# this, so without it the tool works in CI and crashes on the dev machine.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from earth_agent.plan import PLAN_PATH, Phase, Task, all_tasks, parse_plan, validate

PHASE_COLOUR = "5319e7"
AREA_COLOUR = "0e8a16"
TYPE_COLOURS = {
    "type:task": "1d76db",
    "type:bug": "d73a4a",
    "type:spike": "fbca04",
    "type:decision": "c5def5",
    "blocked": "b60205",
}


def gh(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    """Run a ``gh`` command, capturing output."""
    # encoding is explicit: subprocess defaults to the locale codec, which on
    # Windows is cp1252 and silently mangles the en dashes and >= signs in task
    # titles. That made the duplicate check miss, and created four duplicate issues.
    return subprocess.run(
        ["gh", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=check,
    )


def require_gh() -> None:
    try:
        gh("auth", "status")
    except FileNotFoundError:
        sys.exit("GitHub CLI not found. Install it, then run: gh auth login")
    except subprocess.CalledProcessError as exc:
        sys.exit(f"GitHub CLI is not authenticated. Run: gh auth login\n{exc.stderr}")


def print_summary(phases: dict[str, Phase]) -> float:
    total = 0.0
    print(f"Parsed {len(phases)} phases, {len(all_tasks(phases))} tasks from {PLAN_PATH.name}\n")
    for phase in phases.values():
        days = phase.planned_days
        total += days
        print(
            f"  {phase.id}  {phase.name:<38} weeks {phase.weeks:<8} "
            f"{len(phase.tasks):>2} tasks  {days:>5.1f} days   gate {phase.gate_id}"
        )
    print(f"  {'TOTAL':<48} {len(all_tasks(phases)):>2} tasks  {total:>5.1f} days\n")
    return total


def issue_body(task: Task, phase: Phase) -> str:
    deps = ", ".join(task.deps) if task.deps else "none"
    return (
        f"**Phase:** {task.phase} — {phase.name}\n"
        f"**Area:** {task.area}\n"
        f"**Estimate:** {task.days} day(s)\n"
        f"**Depends on:** {deps}\n\n"
        f"### Acceptance criterion\n"
        f"{task.acceptance}\n\n"
        f"### Evidence of completion\n"
        f"_Link the output, test run or screenshot that demonstrates the criterion._\n\n"
        f"---\n"
        f"### Phase exit gate ({phase.gate_id})\n"
        f"{phase.gate}\n\n"
        f"<sub>Generated from `IMPLEMENTATION-PLAN.md`. Edit the plan, then re-run "
        f"`tools/create_github_issues.py`.</sub>\n"
    )


def sync_labels(repo: str, phases: dict[str, Phase]) -> None:
    labels: dict[str, str] = {f"phase:{p}": PHASE_COLOUR for p in phases}
    labels |= {f"area:{t.area}": AREA_COLOUR for t in all_tasks(phases)}
    labels |= TYPE_COLOURS
    for name, colour in labels.items():
        gh("label", "create", name, "--color", colour, "--repo", repo, "--force", check=False)
    print(f"synced {len(labels)} labels")


def sync_milestones(repo: str, phases: dict[str, Phase]) -> None:
    existing = json.loads(gh("api", f"repos/{repo}/milestones?state=all&per_page=100").stdout)
    have = {m["title"] for m in existing}
    for phase in phases.values():
        if phase.milestone in have:
            continue
        gh(
            "api",
            f"repos/{repo}/milestones",
            "-f",
            f"title={phase.milestone}",
            "-f",
            f"description=Exit gate {phase.gate_id}: {phase.gate}",
        )
        print(f"created milestone {phase.milestone}")


def sync_issues(repo: str, phases: dict[str, Phase]) -> None:
    listed = gh(
        "issue", "list", "--repo", repo, "--state", "all", "--limit", "1000", "--json", "title"
    ).stdout
    have = {i["title"] for i in json.loads(listed)}
    created = skipped = 0
    for phase in phases.values():
        for task in phase.tasks:
            if task.issue_title in have:
                skipped += 1
                continue
            gh(
                "issue",
                "create",
                "--repo",
                repo,
                "--title",
                task.issue_title,
                "--body",
                issue_body(task, phase),
                "--milestone",
                phase.milestone,
                "--label",
                f"phase:{task.phase},area:{task.area},type:task",
            )
            created += 1
            print(f"created {task.issue_title}")
    print(f"\nissues: {created} created, {skipped} already present")


def reconcile(repo: str, phases: dict[str, Phase]) -> int:
    """Compare the plan against GitHub and report drift. Returns an exit code.

    Worth having because drift is silent: a retitled task creates a new issue and
    orphans the old one, and an encoding fault can duplicate issues that already
    exist. Both happened before this check existed.
    """
    tasks = all_tasks(phases)
    planned = {t.issue_title for t in tasks}
    done = sum(1 for t in tasks if t.done)

    issues = json.loads(
        gh(
            "issue",
            "list",
            "--repo",
            repo,
            "--state",
            "all",
            "--limit",
            "300",
            "--json",
            "number,title,state",
        ).stdout
    )
    open_issues = {i["title"]: i["number"] for i in issues if i["state"] == "OPEN"}
    all_titles = {i["title"] for i in issues}

    missing = planned - all_titles
    unplanned = set(open_issues) - planned
    seen: dict[str, list[int]] = {}
    for issue in issues:
        if issue["state"] == "OPEN":
            seen.setdefault(issue["title"], []).append(issue["number"])
    duplicates = {t: ns for t, ns in seen.items() if len(ns) > 1}

    print(f"  plan tasks          {len(tasks)}  ({done} done)")
    print(f"  open issues         {len(open_issues)}  (expected {len(tasks) - done})")
    for label, items in [("planned but absent", missing), ("open but unplanned", unplanned)]:
        print(f"  {label}  {len(items)}")
        for item in sorted(items):
            print(f"    - {item}")
    print(f"  duplicate titles    {len(duplicates)}")
    for title, numbers in duplicates.items():
        print(f"    - {numbers}: {title}")

    if missing or unplanned or duplicates:
        print("\nTracker has drifted from the plan.")
        return 1
    print("\nTracker matches the plan.")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, default=PLAN_PATH)
    parser.add_argument("--repo", help="OWNER/NAME")
    parser.add_argument("--apply", action="store_true", help="create labels, milestones and issues")
    parser.add_argument(
        "--check", action="store_true", help="compare the plan against GitHub and report drift"
    )
    args = parser.parse_args()

    phases = parse_plan(args.plan)
    print_summary(phases)

    if problems := validate(phases):
        print("PLAN INTEGRITY PROBLEMS:")
        for problem in problems:
            print(f"  - {problem}")
        sys.exit(1)
    print("Plan integrity: OK\n")

    if args.check:
        if not args.repo:
            sys.exit("--repo OWNER/NAME is required with --check")
        require_gh()
        sys.exit(reconcile(args.repo, phases))

    if not args.apply:
        for task in all_tasks(phases):
            deps = f" after {','.join(task.deps)}" if task.deps else ""
            print(
                f"[dry-run] {task.id} | {task.area:<9} | {task.days:>4}d{deps:<22} | {task.title}"
            )
        print("\nDry run only. Add --repo OWNER/NAME --apply to create these on GitHub.")
        return

    if not args.repo:
        sys.exit("--repo OWNER/NAME is required with --apply")

    require_gh()
    sync_labels(args.repo, phases)
    sync_milestones(args.repo, phases)
    sync_issues(args.repo, phases)


if __name__ == "__main__":
    main()
