"""Durations from a fork/join pipeline and incomplete attempts."""

from datetime import UTC, datetime, timedelta

import pytest

from .ci_timing import feedback, measure, measure_attempts, opportunity, required_wait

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
        api: retry | {"created_at": at(-5)},
        f"org/project/contents/{PATH}?ref={first['head_sha']}": {
            "content": base64.b64encode(source)
        },
        api + "/attempts/1": first,
        api + "/attempts/2": retry,
        api + "/attempts/1/jobs?per_page=100": jobs,
        api + "/attempts/2/jobs?per_page=100": rerun,
    }
    monkeypatch.setattr(ci_timing, "_api", calls.__getitem__)
    a, b = ci_timing.fetch("org/project", 100)
    assert b["created"] == retry["created_at"]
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
        {
            "run": 100,
            "outcomes": ["failure", "success"],
            "until_first_success_seconds": 700,
            "reruns": [
                {
                    "attempt": 2,
                    "gap_seconds": None,
                    "wait_seconds": 420,
                    "runner_seconds": 660,
                    "carried_jobs": [],
                }
            ],
        }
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


def partial_retry():
    """The second attempt has new job IDs and copies earlier successful job timings."""
    first, jobs, digest = evidence()
    retry, rerun, _ = evidence()
    first["conclusion"] = jobs["jobs"][-1]["conclusion"] = "failure"
    jobs["jobs"][-1]["steps"][0]["conclusion"] = "failure"
    retry.update(run_attempt=2, created_at=at(500), updated_at=at(604))
    for old, new in zip(jobs["jobs"], rerun["jobs"], strict=True):
        old["runner_id"] = new["runner_id"] = 100 + old["id"]
        new.update(run_attempt=2, created_at=at(500), id=new["id"] + 50)
    last = rerun["jobs"][-1]
    last.update(started_at=at(510), completed_at=at(600))
    last["steps"][0].update(started_at=at(560), completed_at=at(600))
    for group in [jobs, rerun]:
        group["jobs"].append(
            dict(
                group["jobs"][0],
                id=999,
                name="Other release",
                conclusion="skipped",
                steps=[],
                started_at=at(500),
                completed_at=at(0),
            )
        )
        group["total_count"] += 1
    return [
        dict(run=first, jobs=jobs, workflow_sha256=digest),
        dict(run=retry, jobs=rerun, workflow_sha256=digest),
    ]


def test_only_retried_work_counts_but_wait_includes_time_between_attempts():
    first, retry = partial_retry()
    a, b = measure_attempts([retry, first])
    assert (a["runner_seconds"], b["runner_seconds"]) == (660, 90)
    assert (a["wait_seconds"], b["wait_seconds"]) == (420, 100)
    lint, unit, package, skipped = b["jobs"]
    assert lint["carried_from"] == {"attempt": 1, "job": 0}
    assert unit["carried_from"] == {"attempt": 1, "job": 1}
    assert "carried_from" not in package and "carried_from" not in skipped
    assert lint["queued_seconds"] is None and package["queued_seconds"] == 10
    assert b["last"] == ["Package"]
    assert feedback([a, b])["retries"][0]["until_first_success_seconds"] is None
    required = {"Lint", "Unit", "Package"}
    report = feedback([a, b], required)
    assert report["failures"][0]["first_failed_step"]["after_seconds"] == 420
    assert report["retries"][0]["until_first_success_seconds"] == 600
    assert report["retries"][0]["reruns"] == [
        {
            "attempt": 2,
            "gap_seconds": 80,
            "wait_seconds": 100,
            "runner_seconds": 90,
            "carried_jobs": ["Lint", "Unit"],
        }
    ]
    for incorrect in [required | {"Other release"}, required - {"Unit"}, required | {"Missing"}]:
        assert feedback([a, b], incorrect)["retries"][0]["until_first_success_seconds"] is None


@pytest.mark.parametrize(
    "mismatch",
    [
        "missing",
        "attempt",
        "revision",
        "digest",
        "runner",
        "steps",
        "time",
        "failed",
        "ambiguous",
        "duplicate",
        "reversed",
        "missing_runner",
    ],
)
def test_previous_work_needs_one_matching_success_on_the_same_run(mismatch):
    first, retry = partial_retry()
    old, new = first["jobs"]["jobs"][0], retry["jobs"]["jobs"][0]
    inputs = [first, retry]
    if mismatch == "missing":
        inputs = [retry]
    elif mismatch == "attempt":
        retry["run"]["run_attempt"] = 3
        for job in retry["jobs"]["jobs"]:
            job["run_attempt"] = 3
    elif mismatch == "revision":
        first["run"]["head_sha"] = "a" * 40
        for job in first["jobs"]["jobs"]:
            job["head_sha"] = "a" * 40
    elif mismatch == "digest":
        retry["workflow_sha256"] = "b" * 64
    elif mismatch == "runner":
        new["runner_id"] += 1
    elif mismatch == "steps":
        old["steps"][0]["name"] = "Other"
    elif mismatch == "time":
        new["started_at"] = at(1)
    elif mismatch == "failed":
        old["conclusion"] = "failure"
    elif mismatch in {"ambiguous", "duplicate"}:
        group = first["jobs"] if mismatch == "ambiguous" else retry["jobs"]
        group["jobs"].append(dict(group["jobs"][0], id=1234))
        group["total_count"] += 1
    elif mismatch == "reversed":
        new["created_at"] = at(100)
    else:
        del old["runner_id"], new["runner_id"]
    with pytest.raises(ValueError):
        measure_attempts(inputs)


def test_skipped_or_missing_required_job_cannot_look_like_a_success():
    first, retry = partial_retry()
    a, b = measure_attempts([first, retry])
    needed = {"Lint", "Unit", "Package"}
    assert required_wait([b], {PATH}, needed)["wait_seconds"] is None
    assert required_wait([a, b | {"finished": at(400)}], {PATH}, needed)["wait_seconds"] is None
    a["jobs"][-1]["outcome"] = "failure"
    assert required_wait([a, b], {PATH}, needed)["wait_seconds"] is None
    a["jobs"][-1]["outcome"] = "skipped"
    b["jobs"].pop(0)
    assert required_wait([a, b], {PATH}, needed)["wait_seconds"] is None
    b["jobs"].pop()  # Even with no skips, the earlier Lint obligation remains.
    assert required_wait([a, b], {PATH})["wait_seconds"] is None


def test_late_publication_is_not_inferred_from_a_skipped_workflow():
    run, jobs, digest = evidence()
    for job in jobs["jobs"]:
        job.update(conclusion="skipped", steps=[])
    row = measure(run, jobs, digest)
    assert row["wait_seconds"] is None and row["last"] == []
    assert required_wait([row], {PATH})["wait_seconds"] is None


def test_incomplete_clocks_and_repeated_attempts_cannot_explain_a_retry():
    first, retry = partial_retry()
    with pytest.raises(ValueError, match="Repeated"):
        measure_attempts([first, first])
    del retry["jobs"]["jobs"][0]["created_at"]
    with pytest.raises(ValueError, match="attribute"):
        measure_attempts([first, retry])
