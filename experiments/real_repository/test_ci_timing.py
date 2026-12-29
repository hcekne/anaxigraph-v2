"""Durations from a fork/join pipeline and incomplete attempts."""

from datetime import UTC, datetime, timedelta

import pytest

from .ci_timing import feedback, measure, opportunity, required_wait

PATH = ".github/workflows/test.yml"
REVIEW = {"workflow": PATH, "sha256": "a" * 64, "repository": "org/project", "move": "Smoke test"}


def at(second):
    return (datetime(2026, 1, 1, tzinfo=UTC) + timedelta(seconds=second)).isoformat()


def evidence():
    run = {
        "repository": {"full_name": "org/project"},
        "id": 100,
        "head_sha": "b" * 40,
        "path": PATH,
        "run_attempt": 1,
        "event": "push",
        "conclusion": "success",
        "created_at": at(0),
        "updated_at": at(422),
    }
    jobs = []
    for i, (name, start, end) in enumerate(
        [("Lint", 0, 240), ("Unit", 0, 360), ("Package", 360, 420)]
    ):
        jobs.append(
            {
                "id": i,
                "name": name,
                "head_sha": run["head_sha"],
                "run_id": 100,
                "run_attempt": 1,
                "labels": ["ubuntu-latest"],
                "created_at": at(start),
                "started_at": at(start),
                "completed_at": at(end),
                "conclusion": "success",
                "steps": [
                    {
                        "name": "Smoke test",
                        "started_at": at(end - 40),
                        "completed_at": at(end),
                        "conclusion": "success",
                    }
                ],
            }
        )
    return run, {"total_count": 3, "jobs": jobs}, REVIEW["sha256"]


def test_fork_join_wall_time_and_billed_work_are_different():
    result = measure(*evidence())
    assert result["wait_seconds"] == 420
    assert result["runner_seconds"] == 660
    assert result["workflow_seconds"] == 422
    assert result["last"] == ["Package"]
    assert required_wait([result], {PATH}) == {
        "wait_seconds": 420,
        "first_pass": True,
        "last": [PATH],
    }
    assert required_wait([result], None)["wait_seconds"] is None
    assert required_wait([result], {PATH, "Audit"})["wait_seconds"] is None
    audit = result | {"run": 101, "workflow": "Audit", "finished": at(510)}
    assert required_wait([result, audit], {PATH, "Audit"})["last"] == ["Audit"]
    assert required_wait([result, audit], {PATH, "Audit"})["wait_seconds"] == 510


def test_queueing_is_in_wait_even_when_queue_breakdown_is_unknown():
    run, jobs, digest = evidence()
    jobs["jobs"][-1].update(started_at=at(380))
    jobs["jobs"][0].pop("created_at")
    row = measure(run, jobs, digest)
    assert row["jobs"][0]["queued_seconds"] is None
    assert row["jobs"][-1]["queued_seconds"] == 20
    assert row["wait_seconds"] == 420
    assert row["runner_seconds"] == 640


@pytest.mark.parametrize("state", ["failure", "cancelled"])
def test_failed_first_attempt_cannot_disappear_on_retry(state):
    initial = measure(*evidence()) | {"outcome": state}
    retry = measure(*evidence()) | {"attempt": 2, "finished": at(900)}
    assert required_wait([initial], {PATH})["wait_seconds"] is None
    assert required_wait([retry], {PATH})["wait_seconds"] is None
    assert required_wait([retry, initial], {PATH}) == {
        "wait_seconds": 900,
        "first_pass": False,
        "last": [PATH],
    }
    assert initial["outcome"] == state
    with pytest.raises(ValueError):
        opportunity([initial, retry], REVIEW, "Package")


@pytest.mark.parametrize(
    "change",
    [
        {"head_sha": "d" * 40},
        {"run_id": 200},
        {"run_attempt": 2},
        {"id": 1},
        {"completed_at": at(-1)},
        {"started_at": at(19), "completed_at": at(100)},
    ],
)
def test_mismatched_identity_or_clocks(change):
    run, jobs, digest = evidence()
    jobs["jobs"][0].update(change)
    with pytest.raises(ValueError):
        measure(run, jobs, digest)


def test_partial_jobs_or_history_never_establish_a_saving():
    run, jobs, digest = evidence()
    jobs["total_count"] = 4
    with pytest.raises(ValueError, match="Missing"):
        measure(run, jobs, digest)
    result = measure(*evidence())
    for rows in (
        [],
        [result, result],
        [result | {"workflow_sha256": "e" * 64}],
        [result | {"attempt": 2}],
    ):
        with pytest.raises(ValueError):
            opportunity(rows, REVIEW, "Package")
    result["jobs"][-1]["steps"] = []
    with pytest.raises(ValueError, match="timing"):
        opportunity([result], REVIEW, "Package")


def test_overlap_is_limited_by_other_jobs_and_is_only_a_hypothesis():
    run, jobs, digest = evidence()
    jobs["jobs"][1]["completed_at"] = at(411)
    row = measure(run, jobs, digest)
    report = opportunity([row], REVIEW, "Package")
    assert report["median_overlap_ceiling_seconds"] == 9
    assert report["median_check_seconds"] == 40
    assert report["measured_saving_seconds"] is None
    assert opportunity([row], REVIEW, "Lint")["median_overlap_ceiling_seconds"] == 0
    jobs["jobs"][1]["completed_at"] = at(420)
    assert (
        opportunity([measure(run, jobs, digest)], REVIEW, "Package")[
            "median_overlap_ceiling_seconds"
        ]
        == 0
    )


def test_fetch_binds_each_attempt_to_its_source_and_keeps_the_original_failure(monkeypatch):
    import base64
    import hashlib

    from . import ci_timing

    first, jobs, _ = evidence()
    first["conclusion"] = "failure"
    jobs["jobs"][0]["conclusion"] = "failure"
    jobs["jobs"][0]["steps"][0]["conclusion"] = "failure"
    retry, rerun, _ = evidence()
    retry["run_attempt"] = 2
    for job in rerun["jobs"]:
        job["run_attempt"] = 2
    source = b"name: Build\n"
    api = "org/project/actions/runs/100"
    calls = {
        api: retry,
        f"org/project/contents/{PATH}?ref={first['head_sha']}": {
            "content": base64.b64encode(source)
        },
        api + "/attempts/1": first,
        api + "/attempts/1/jobs?per_page=100": jobs,
        api + "/attempts/2/jobs?per_page=100": rerun,
    }
    monkeypatch.setattr(ci_timing, "_api", calls.__getitem__)
    a, b = ci_timing.fetch("org/project", 100)
    assert a["workflow_sha256"] == b["workflow_sha256"] == hashlib.sha256(source).hexdigest()
    assert a["first_failed_step"] == {"job": "Lint", "step": "Smoke test", "after_seconds": 240}
    assert b["first_failed_step"] is None
    assert [a["attempt"], b["attempt"]] == [1, 2]
    first["head_sha"] = "f" * 40
    with pytest.raises(ValueError, match="Different run"):
        ci_timing.fetch("org/project", 100)


def test_feedback_keeps_first_failure_hidden_timings_and_retry_separate():
    a = measure(*evidence())
    failure = a | {
        "outcome": "failure",
        "first_failed_step": {"step": "Lint", "job": "Lint", "after_seconds": 240},
    }
    retry = a | {"attempt": 2, "finished": at(700)}
    result = feedback(
        [
            a | {"run": 101},
            retry,
            failure,
            a | {"run": 102, "outcome": "failure"},
            a | {"run": 103, "outcome": "cancelled"},
        ]
    )
    assert result["runs"] == 4
    assert result["first_attempts"] == {"success": 1, "failure": 2, "cancelled": 1}
    assert result["first_failed_steps"] == {"Lint": 1}
    assert result["median_first_failed_step_seconds"] == 240
    assert result["with_step_timing"] == 1 and len(result["failures"]) == 2
    assert result["retries"] == [
        {"run": 100, "outcomes": ["failure", "success"], "until_first_success_seconds": 700}
    ]
    for invalid in (
        [retry],
        [a, a],
        [a, retry | {"revision": "other"}],
        [a, retry | {"workflow": "other"}],
    ):
        with pytest.raises(ValueError):
            feedback(invalid)


def test_rerunning_a_success_does_not_move_the_first_success_or_erase_later_failures():
    success = measure(*evidence())
    failed = success | {"outcome": "failure", "attempt": 2, "finished": at(600)}
    report = feedback([failed, success])
    assert report["retries"][0]["outcomes"] == ["success", "failure"]
    assert report["retries"][0]["until_first_success_seconds"] == 420
    twice = feedback([success | {"outcome": "failure"}, failed])
    assert twice["retries"][0]["until_first_success_seconds"] is None
    assert twice["median_first_failed_step_seconds"] is None
