"""The implementation plan drives the issue tracker, so it has to stay well-formed.

These tests fail loudly if a task line is malformed, a dependency points at a
task that does not exist, or a phase loses its exit gate. That keeps
``IMPLEMENTATION-PLAN.md`` and GitHub Issues from drifting apart.
"""

from __future__ import annotations

import pytest

from earth_agent.plan import PLAN_PATH, all_tasks, parse_plan, validate

EXPECTED_PHASES = ["P0", "P1", "P2", "P3", "P4", "P5", "P6", "P7"]
WORKING_DAYS_AVAILABLE = 130  # 26 weeks x 5 days, per the plan's capacity note


@pytest.fixture(scope="module")
def phases():
    return parse_plan()


def test_plan_file_exists():
    assert PLAN_PATH.is_file(), f"implementation plan missing at {PLAN_PATH}"


def test_all_phases_present(phases):
    assert list(phases) == EXPECTED_PHASES


def test_every_phase_has_tasks_and_a_gate(phases):
    for phase in phases.values():
        assert phase.tasks, f"{phase.id} has no tasks"
        assert phase.gate_id, f"{phase.id} has no exit gate id"
        assert phase.gate, f"{phase.id} has no exit gate description"


def test_plan_has_no_integrity_problems(phases):
    problems = validate(phases)
    assert not problems, "plan integrity problems:\n  " + "\n  ".join(problems)


def test_task_ids_are_unique_and_well_formed(phases):
    tasks = all_tasks(phases)
    ids = [t.id for t in tasks]
    assert len(ids) == len(set(ids)), "duplicate task ids"
    for task in tasks:
        assert task.id.startswith(task.phase), f"{task.id} is filed under {task.phase}"


def test_every_task_has_an_acceptance_criterion(phases):
    for task in all_tasks(phases):
        assert len(task.acceptance) > 10, f"{task.id} has a thin acceptance criterion"


def test_planned_work_fits_available_capacity(phases):
    """A plan that cannot fit in the calendar is a plan that will slip silently."""
    total = sum(p.planned_days for p in phases.values())
    assert total <= WORKING_DAYS_AVAILABLE, (
        f"planned {total} days exceeds {WORKING_DAYS_AVAILABLE} available; "
        "apply the cut list in the plan or move the launch date"
    )


def test_dependencies_never_point_forward(phases):
    """A task cannot depend on work scheduled in a later phase."""
    order = list(phases)
    by_id = {t.id: t for t in all_tasks(phases)}
    for task in all_tasks(phases):
        for dep in task.deps:
            assert order.index(by_id[dep].phase) <= order.index(task.phase), (
                f"{task.id} ({task.phase}) depends on {dep} ({by_id[dep].phase})"
            )
