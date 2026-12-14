"""Parse and validate ``IMPLEMENTATION-PLAN.md``.

The plan file is the single source of truth for the project's tasks: it drives
GitHub issue creation (``tools/create_github_issues.py``) and the progress
dashboard. Parsing it in code — and testing that it stays well-formed — stops
the plan and the issue tracker drifting apart.

Task lines look like::

    - [ ] **P1-03** | data | Ingest IMERG Late and Early | 2d | P1-02 | Recent days available
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from earth_agent.paths import REPO_ROOT

PLAN_PATH = REPO_ROOT / "IMPLEMENTATION-PLAN.md"

TASK_RE = re.compile(r"^- \[([ x])\] \*\*(P\d-\d+)\*\* \| (.+)$")
# The plan uses typographic dashes. They are written as escapes rather than literal
# characters so the pattern is unambiguous in source and survives copy-paste:
# — is an em dash (the phase title separator), and the week range may contain
# either an en dash or a hyphen, so it is matched loosely as "anything but )".
PHASE_RE = re.compile(r"^### Phase (\d)\s*—\s*(.+?)\s*\(weeks?\s+([^)]+)\)")
GATE_RE = re.compile(r"^\*\*Exit gate (G\d):\*\*\s*(.+)$")
TASK_FIELDS = 5
TASK_ID_RE = re.compile(r"P\d-\d+")


@dataclass(frozen=True)
class Task:
    """One actionable unit of work with an acceptance criterion."""

    id: str
    phase: str
    area: str
    title: str
    days: float
    deps: tuple[str, ...]
    acceptance: str
    done: bool

    @property
    def issue_title(self) -> str:
        return f"[{self.id}] {self.title}"


@dataclass
class Phase:
    """A group of tasks closed by an exit gate."""

    id: str
    name: str
    weeks: str
    gate_id: str = ""
    gate: str = ""
    tasks: list[Task] = field(default_factory=list)

    @property
    def planned_days(self) -> float:
        return sum(t.days for t in self.tasks)

    @property
    def milestone(self) -> str:
        return f"M{self.id[1]} {self.name}"


class PlanError(ValueError):
    """Raised when the plan file cannot be parsed."""


def parse_plan(path: Path | None = None) -> dict[str, Phase]:
    """Parse the plan into an ordered mapping of phase id to :class:`Phase`."""
    path = path or PLAN_PATH
    if not path.is_file():
        raise PlanError(f"plan file not found: {path}")

    phases: dict[str, Phase] = {}
    current: Phase | None = None

    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if m := PHASE_RE.match(line):
            current = Phase(id=f"P{m.group(1)}", name=m.group(2).strip(), weeks=m.group(3))
            phases[current.id] = current
            continue

        if (m := GATE_RE.match(line)) and current is not None:
            current.gate_id, current.gate = m.group(1), m.group(2).strip()
            continue

        if m := TASK_RE.match(line):
            if current is None:
                raise PlanError(
                    f"line {lineno}: task {m.group(2)} appears before any phase heading"
                )
            parts = [p.strip() for p in m.group(3).split(" | ")]
            if len(parts) != TASK_FIELDS:
                raise PlanError(
                    f"line {lineno}: task {m.group(2)} has {len(parts)} fields, expected "
                    f"{TASK_FIELDS} (area | title | days | deps | acceptance)"
                )
            area, title, days, deps, acceptance = parts
            try:
                day_count = float(days.rstrip("d"))
            except ValueError as exc:
                raise PlanError(
                    f"line {lineno}: task {m.group(2)} has bad days value {days!r}"
                ) from exc
            current.tasks.append(
                Task(
                    id=m.group(2),
                    phase=current.id,
                    area=area,
                    title=title,
                    days=day_count,
                    deps=tuple(TASK_ID_RE.findall(deps)),
                    acceptance=acceptance,
                    done=m.group(1) == "x",
                )
            )

    if not phases:
        raise PlanError(f"no phases found in {path}; has the heading format changed?")
    return phases


def all_tasks(phases: dict[str, Phase]) -> list[Task]:
    """Every task across every phase, in plan order."""
    return [t for p in phases.values() for t in p.tasks]


def validate(phases: dict[str, Phase]) -> list[str]:
    """Return a list of integrity problems. An empty list means the plan is sound."""
    problems: list[str] = []
    tasks = all_tasks(phases)
    by_id = {t.id: t for t in tasks}

    if len(by_id) != len(tasks):
        seen: set[str] = set()
        for t in tasks:
            if t.id in seen:
                problems.append(f"{t.id}: duplicate task id")
            seen.add(t.id)

    phase_order = list(phases)
    for task in tasks:
        for dep in task.deps:
            if dep not in by_id:
                problems.append(f"{task.id}: depends on unknown task {dep}")
                continue
            # A task may depend on an earlier phase or its own, never a later one.
            if phase_order.index(by_id[dep].phase) > phase_order.index(task.phase):
                problems.append(
                    f"{task.id} (phase {task.phase}) depends on {dep} in later phase {by_id[dep].phase}"
                )
        if dep_self := [d for d in task.deps if d == task.id]:
            problems.append(f"{task.id}: depends on itself {dep_self}")
        if not task.acceptance:
            problems.append(f"{task.id}: missing acceptance criterion")
        if task.days <= 0:
            problems.append(f"{task.id}: non-positive estimate {task.days}")

    for phase in phases.values():
        if not phase.tasks:
            problems.append(f"{phase.id}: has no tasks")
        if not phase.gate:
            problems.append(f"{phase.id}: has no exit gate")

    return problems
