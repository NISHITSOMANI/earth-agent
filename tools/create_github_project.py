#!/usr/bin/env python3
"""Create the GitHub Project board and add every issue to it (task P0-02).

    python tools/create_github_project.py --owner NISHITSOMANI --repo NISHITSOMANI/earth-agent

GitHub Projects need an OAuth scope the default `gh auth login` does not grant.
Run this once first, which opens a browser:

    gh auth refresh -s project,read:project

The board itself is only a view. The real tracker is the issues, milestones and
labels created by `tools/create_github_issues.py`, which need no extra scope --
so if this never runs, the project is still fully tracked.

Safe to re-run: an existing board is reused and issues already on it are skipped.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys

STATUS_COLUMNS = ["Backlog", "Ready", "In progress", "In review", "Done"]
DEFAULT_TITLE = "Earth Agent"


def gh(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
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


def require_scope() -> None:
    result = gh("auth", "status", check=False)
    output = result.stdout + result.stderr
    if "project" not in output:
        sys.exit(
            "The 'project' scope is missing from your gh token, so the board cannot be\n"
            "created. Grant it with:\n\n"
            "    gh auth refresh -s project,read:project\n\n"
            "Nothing else in the tracker needs this: issues, milestones and labels are\n"
            "already in place and are what the plan actually runs on."
        )


def find_or_create(owner: str, title: str) -> str:
    listed = gh("project", "list", "--owner", owner, "--format", "json", check=False)
    if listed.returncode == 0:
        for project in json.loads(listed.stdout or "{}").get("projects", []):
            if project["title"] == title:
                print(f"reusing existing project #{project['number']}")
                return str(project["number"])

    created = gh("project", "create", "--owner", owner, "--title", title, "--format", "json")
    number = str(json.loads(created.stdout)["number"])
    print(f"created project #{number}")
    return number


def ensure_fields(owner: str, number: str) -> None:
    """Add the estimate/actual/phase/gate fields the plan's dashboard tracks."""
    existing = json.loads(
        gh("project", "field-list", number, "--owner", owner, "--format", "json").stdout
    )
    have = {f["name"] for f in existing.get("fields", [])}

    wanted = [
        ("Estimate (days)", "NUMBER", None),
        ("Actual (days)", "NUMBER", None),
        ("Phase", "SINGLE_SELECT", [f"P{i}" for i in range(8)]),
        ("Gate", "SINGLE_SELECT", ["not started", "at risk", "passed", "failed"]),
    ]
    for name, kind, options in wanted:
        if name in have:
            continue
        args = [
            "project",
            "field-create",
            number,
            "--owner",
            owner,
            "--name",
            name,
            "--data-type",
            kind,
        ]
        if options:
            args += ["--single-select-options", ",".join(options)]
        gh(*args, check=False)
        print(f"  field: {name}")

    print("\nNOTE: Projects always provides a Status field, but its options cannot be set")
    print("from the CLI. Open the board once and rename them to:")
    print("  " + " -> ".join(STATUS_COLUMNS))


def add_issues(owner: str, number: str, repo: str) -> None:
    items = json.loads(
        gh(
            "project", "item-list", number, "--owner", owner, "--format", "json", "--limit", "500"
        ).stdout
    )
    on_board = {i.get("content", {}).get("title") for i in items.get("items", [])}

    issues = json.loads(
        gh(
            "issue",
            "list",
            "--repo",
            repo,
            "--state",
            "all",
            "--limit",
            "500",
            "--json",
            "number,title",
        ).stdout
    )
    added = skipped = 0
    for issue in issues:
        if issue["title"] in on_board:
            skipped += 1
            continue
        url = f"https://github.com/{repo}/issues/{issue['number']}"
        if (
            gh(
                "project", "item-add", number, "--owner", owner, "--url", url, check=False
            ).returncode
            == 0
        ):
            added += 1
        if added and added % 10 == 0:
            print(f"  added {added}...")
    print(f"\nitems: {added} added, {skipped} already present")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--owner", required=True)
    parser.add_argument("--repo", required=True, help="OWNER/NAME")
    parser.add_argument("--title", default=DEFAULT_TITLE)
    args = parser.parse_args()

    require_scope()
    number = find_or_create(args.owner, args.title)
    ensure_fields(args.owner, number)
    add_issues(args.owner, number, args.repo)
    print(f"\nboard: https://github.com/users/{args.owner}/projects/{number}")


if __name__ == "__main__":
    main()
