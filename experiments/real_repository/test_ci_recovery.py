"""A green workflow is evidence for its revision. Edit intent requires a separate review."""

import json
import subprocess
import sys
from datetime import datetime, timedelta

import pytest

from .ci_recovery import recovery
from .test_ci_reuse import WORKFLOW, git
from .test_ci_reuse import history as history


@pytest.fixture
def pair(history):
    first, push = history
    first.update(
        outcome="failure", first_failed_step={"step": "Failed assertion", "after_seconds": 10}
    )
    first["jobs"][0]["outcome"] = "failure"
    second = push(2, "src/app.py", "total = 1")
    edit = dict(run=2, revision=second["revision"], addresses=1, reason="Fix the total")
    return first, second, edit


def test_count_reviewed_repairs_and_each_second_once(tmp_path, pair):
    first, second, edit = pair
    row = recovery(tmp_path, [second, first], {"Test"})
    assert row["until_pass_seconds"] == 90 and row["after_failure_seconds"] == 80
    assert row["runner_seconds"] == 58
    assert row["observed"] == {"elapsed_seconds": 90, "in_ci_seconds": 60, "between_seconds": 30}
    assert row["reviewed_repairs"] == 0 and row["unreviewed_pushes"] == [2]
    first["finished"] = (
        datetime.fromisoformat(second["created"]) + timedelta(seconds=5)
    ).isoformat()
    first["jobs"][0]["finished"] = first["finished"]
    row = recovery(tmp_path, [first, second], {"Test"}, [edit])
    assert row["observed"] == {"elapsed_seconds": 90, "in_ci_seconds": 90, "between_seconds": 0}
    assert row["later_pushes"] == row["reviewed_repairs"] == 1
    assert row["reruns"] == 0 and row["unreviewed_pushes"] == []


def test_same_revision_retry_is_never_a_repair(tmp_path, pair):
    first, second, edit = pair
    retry = second | {"run": 1, "revision": first["revision"], "attempt": 2}
    report = recovery(tmp_path, [first, retry], {"Test"})
    assert report["until_pass_seconds"] == 90
    assert report["reruns"] == 1 and report["reviewed_repairs"] == report["later_pushes"] == 0
    with pytest.raises(ValueError):
        recovery(tmp_path, [first, retry], {"Test"}, [edit])


def test_no_claim_for_missing_jobs_costs_or_timing(tmp_path, pair):
    first, second, _ = pair
    first.update(runner_seconds=None, first_failed_step=None)
    unknown = recovery(tmp_path, [first, second], {"Test", "Consumer"})
    assert unknown["runner_seconds"] is unknown["first_failed_step_seconds"] is None
    assert unknown["until_pass_seconds"] is unknown["after_failure_seconds"] is None
    assert recovery(tmp_path, [first], {"Test"})["until_pass_seconds"] is None
    second["jobs"][0]["outcome"] = "skipped"
    assert recovery(tmp_path, [first, second], {"Test"})["until_pass_seconds"] is None
    second.update(outcome=None, finished=None)
    pending = recovery(tmp_path, [first, second], {"Test"})
    assert pending["observed"] is pending["until_pass_seconds"] is None


def test_missing_or_inconsistent_job_end_cannot_credit_a_success(tmp_path, pair):
    first, second, _ = pair
    for value in [None, first["finished"], second["created"]]:
        second["jobs"][0]["finished"] = value
        report = recovery(tmp_path, [first, second], {"Test"})
        assert report["observed"] is report["until_pass_seconds"] is None


def test_require_the_actual_failed_push_and_an_earlier_failure(tmp_path, pair, history):
    first, second, edit = pair
    for bad in [
        {"reason": " "},
        {"run": 1},
        {"revision": first["revision"]},
        {"addresses": 2},
        {"addresses": True},
    ]:
        with pytest.raises(ValueError):
            recovery(tmp_path, [first, second], {"Test"}, [edit | bad])
    with pytest.raises(ValueError):
        recovery(tmp_path, [first, second], {"Test"}, [edit, edit])
    late = first | {
        "finished": second["finished"],
        "first_failed_step": {"step": "Failed assertion", "after_seconds": 65},
    }
    with pytest.raises(ValueError, match="earlier"):
        recovery(tmp_path, [late, second], {"Test"}, [edit])
    _, push = history
    third = push(3, WORKFLOW, "name: Changed\n")
    with pytest.raises(ValueError, match="first-parent"):
        recovery(tmp_path, [first, third], {"Test"})
    with pytest.raises(ValueError, match="successful"):
        recovery(tmp_path, [first, second, third], {"Test"})


@pytest.mark.parametrize(
    "change",
    [
        {"workflow_sha256": "0" * 64},
        {"branch": "other"},
        {"head_repository": "other/repo"},
        {"attempt": 2},
        {"event": "pull_request"},
    ],
)
def test_reject_unrelated_pushes_and_missing_attempts(tmp_path, pair, change):
    first, second, _ = pair
    with pytest.raises(ValueError):
        recovery(tmp_path, [first, second | change], {"Test"})


def test_cli_reports_a_workflow_change_and_separates_other_edits(tmp_path, pair, history):
    first, second, edit = pair
    second["outcome"] = second["jobs"][0]["outcome"] = "failure"
    _, push = history
    third = push(3, WORKFLOW, "name: Changed\n")
    log, reviews = tmp_path / "attempts.json", tmp_path / "edits.json"
    log.write_text(json.dumps([first, second, third]))
    reviews.write_text(
        json.dumps(
            [
                edit | {"addresses": None, "reason": "Unrelated change"},
                dict(run=3, revision=third["revision"], addresses=2, reason="Repair the workflow"),
            ]
        )
    )
    before = git(tmp_path, "status", "--porcelain")
    report = json.loads(
        subprocess.check_output(
            [
                sys.executable,
                "-m",
                "experiments.real_repository.ci_recovery",
                tmp_path,
                log,
                "--reviews",
                reviews,
                "--required-job",
                "Test",
            ]
        )
    )
    assert report["workflow_changed"] is True
    assert report["failures"] == report["later_pushes"] == 2
    assert report["reviewed_repairs"] == 1 and report["unreviewed_pushes"] == []
    assert report["until_pass_seconds"] == 150
    assert git(tmp_path, "status", "--porcelain") == before
    assert git(tmp_path, "rev-parse", "HEAD") == third["revision"]


@pytest.fixture
def task_run(history):
    baseline, push = history
    first = push(2, "tests/test_limits.py", "def test_count(): assert False\n")
    task = dict(
        id="invoice-total",
        repository="org/shop",
        workflow=WORKFLOW,
        branch="main",
        base=baseline["revision"],
        candidate=first["revision"],
        started=baseline["created"],
    )
    return task, first, push


def test_cli_times_the_first_pass_from_a_declared_task_start(tmp_path, task_run):
    task, first, _ = task_run
    attempts, start = tmp_path / "attempts.json", tmp_path / "start.json"
    attempts.write_text(json.dumps([first]))
    start.write_text(json.dumps(task))
    result = json.loads(
        subprocess.check_output(
            [
                sys.executable,
                "-m",
                "experiments.real_repository.ci_recovery",
                tmp_path,
                attempts,
                "--required-job",
                "Test",
                "--task",
                start,
            ]
        )
    )
    assert result["until_pass_seconds"] == 30
    assert result["runner_seconds"] == 29
    assert result["task"] == task | dict(
        before_ci_seconds=60,
        until_pass_seconds=90,
        first_pass=True,
        first_failed_step_seconds=None,
        repair_pushes=0,
    )
    with pytest.raises(ValueError, match="failed push"):
        recovery(tmp_path, [first], ["Test"])


def test_repair_task_keeps_preparation_gaps_and_a_retry_distinct(tmp_path, task_run):
    task, first, push = task_run
    first.update(outcome="failure", first_failed_step={"step": "Unit", "after_seconds": 12})
    first["jobs"][0]["outcome"] = "failure"
    retry = first | {"attempt": 2, "created": first["finished"], "finished": "2026-01-01T00:02:50Z"}
    retry["jobs"] = [first["jobs"][0] | {"finished": retry["finished"]}]
    fixed = push(3, "src/app.py", "total = 5")
    task["candidate"] = fixed["revision"]
    rows = [first, retry, fixed]
    unknown = recovery(tmp_path, rows, ["Test"], task=task)
    assert unknown["task"]["repair_pushes"] is None
    edit = dict(run=3, revision=fixed["revision"], addresses=2, reason="Include tax")
    result = recovery(tmp_path, rows, ["Test"], [edit], task=task)
    assert result["reruns"] == 1
    assert result["observed"]["in_ci_seconds"] == 80
    assert result["observed"]["between_seconds"] == 10
    assert result["task"] == task | dict(
        before_ci_seconds=60,
        until_pass_seconds=150,
        first_pass=False,
        first_failed_step_seconds=72,
        repair_pushes=1,
    )


def test_incomplete_required_checks_do_not_become_task_success(tmp_path, task_run):
    task, first, _ = task_run
    missing = recovery(tmp_path, [first], ["Test", "Consumer"], task=task)
    assert missing["task"]["first_pass"] is missing["task"]["until_pass_seconds"] is None
    first.update(outcome=None, finished=None)
    pending = recovery(tmp_path, [first], ["Test"], task=task)
    assert pending["task"]["first_pass"] is pending["task"]["until_pass_seconds"] is None


@pytest.mark.parametrize(
    "field,bad",
    [
        ("base", "0" * 40),
        ("candidate", "1" * 40),
        ("id", "  "),
        ("workflow", "other"),
        ("repository", "other/repo"),
        ("branch", "else"),
        ("started", "2026-01-01T00:02:25Z"),
        ("started", "2026-01-01T00:00:00"),
        ("base", None),
    ],
)
def test_reject_task_against_another_source_or_clock(tmp_path, task_run, field, bad):
    task, first, _ = task_run
    with pytest.raises(ValueError):
        recovery(tmp_path, [first], ["Test"], task=task | {field: bad})


def test_earliest_completed_failed_step_can_be_on_a_later_overlapping_push(tmp_path, task_run):
    task, first, push = task_run
    second = push(3, "src/app.py", "total = 5", outcome="failure")
    task["candidate"] = second["revision"]
    first.update(
        outcome="failure",
        finished=second["finished"],
        first_failed_step={"step": "Unit", "after_seconds": 85},
    )
    first["jobs"][0].update(outcome="failure", finished=first["finished"])
    second["first_failed_step"] = {"step": "Lint", "after_seconds": 4}
    result = recovery(tmp_path, [first, second], ["Test"], task=task)
    assert result["task"]["first_failed_step_seconds"] == 124
    assert result["observed"]["in_ci_seconds"] == 90
    assert result["task"]["until_pass_seconds"] is None
    assert result["task"]["first_pass"] is False


@pytest.fixture
def case_clock(task_run):
    task, first, _ = task_run
    stamp = first["finished"]
    step = dict(name="Tests", seconds=22, finished=stamp, outcome="failure")
    first["jobs"] = [
        first["jobs"][0] | dict(id=n, name=f"Test {n}", outcome="failure", steps=[step])
        for n in (14, 15)
    ]
    first.update(outcome="failure", first_failed_step={"step": "Tests", "after_seconds": 30})
    target = "tests/test_limits.py::test_count"
    reports = [
        dict(
            run=first["run"],
            job=n,
            attempt=1,
            revision=first["revision"],
            status="completed",
            conclusion="failure",
            log_sha256=f"{n:064x}",
            cases_pytest=["python", "-m", "pytest", "-q", "--", target],
            first_case=dict(kind="notice", target=target, timestamp=f"2026-01-01T00:02:{34 - n}Z"),
        )
        for n in (14, 15)
    ]
    return task, first, reports


def test_first_case_clock_preserves_failed_status_and_both_start_times(tmp_path, case_clock):
    task, first, reports = case_clock
    # A repair in the current checkout must not erase the first hint.
    (tmp_path / "tests/test_limits.py").write_text("def test_renamed(): pass\n")

    def clock():
        return recovery(
            tmp_path, [first], ["Test 14", "Test 15"], task=task, pytest_reports=reports
        )

    result = clock()
    hint = result["first_pytest_case"]
    assert hint["job"] == 15 and hint["before_step_end_seconds"] == 11
    assert hint["target"] == "tests/test_limits.py::test_count"
    assert hint["after_first_push_seconds"] == 19
    assert hint["after_task_start_seconds"] == 79
    assert result["task"]["first_failed_step_seconds"] == 90
    assert result["task"]["until_pass_seconds"] is None
    reports[1].update(first_case=None, cases_pytest=None)
    assert clock()["first_pytest_case"]["job"] == 14
    reports[0].update(first_case=None, cases_pytest=None)
    assert clock()["first_pytest_case"] is None


@pytest.mark.parametrize(
    "fault",
    [
        "missing",
        "duplicate",
        "revision",
        "run",
        "attempt",
        "job",
        "status",
        "digest",
        "early",
        "late",
        "case",
        "command",
        "unknown_definition",
        "partial_log",
        "unrelated_step",
    ],
)
def test_require_complete_matching_failed_job_reports(tmp_path, case_clock, fault):
    task, first, reports = case_clock
    report = reports[0]
    if fault == "missing":
        reports.pop()
    elif fault == "duplicate":
        reports.append(report)
    elif fault in {"run", "attempt", "job"}:
        report[fault] = 99
    elif fault == "revision":
        report["revision"] = "a" * 40
    elif fault == "status":
        report["status"] = "in_progress"
    elif fault == "digest":
        report["log_sha256"] = "absent"
    elif fault == "early":
        report["first_case"]["timestamp"] = "2026-01-01T00:02:07Z"
    elif fault == "late":
        report["first_case"]["timestamp"] = "2026-01-01T00:02:31Z"
    elif fault == "case":
        report["first_case"]["target"] = "tests/test_other.py::test_other"
    elif fault == "command":
        report["cases_pytest"][0] = "other"
    elif fault == "unknown_definition":
        report["first_case"]["target"] = report["cases_pytest"][-1] = (
            "tests/test_limits.py::test_missing"
        )
    elif fault == "partial_log":
        report["failed_steps_and_checkout"] = [2, 4]
    else:
        first["jobs"][0]["steps"][0]["outcome"] = "success"
    with pytest.raises(ValueError):
        recovery(tmp_path, [first], ["Test 14", "Test 15"], task=task, pytest_reports=reports)
