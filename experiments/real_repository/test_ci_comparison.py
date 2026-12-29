"""Only comparable attempts with every required result contribute to a schedule decision."""

from datetime import UTC, datetime, timedelta

import pytest

from .ci_comparison import compare
from .ci_timing import measure


def trial(differences):
    pairs = []
    rows = []
    study = {
        "repository": "org/repo",
        "workflow": ".github/workflows/check.yml",
        "event": "workflow_dispatch",
        "artifacts": ["unit", "sim"],
        "inputs": {"source": "same", "cache": "cold"},
        "runner": ["ubuntu-latest"],
        "target_seconds": 60,
        "minimum_pairs": 2,
        "pairs": pairs,
        "schedules": {},
    }
    for i, gain in enumerate(differences):
        pair = {}
        for arm in ("control", "candidate"):
            original = arm == "control"
            expected = (
                {"test": ["Test", "Simulate"]}
                if original
                else {"test": ["Test"], "sim": ["Simulate"]}
            )
            spec = study["schedules"][arm] = {
                "jobs": expected,
                "revision": ("a" if original else "b") * 40,
                "workflow_sha256": ("c" if original else "d") * 64,
            }
            identity = pair[arm] = len(rows) + 1
            start = datetime(2026, 1, 1, tzinfo=UTC) + timedelta(
                hours=i, seconds=int(i % 2 == original)
            )
            duration = 300 if original else 300 - gain
            run = {
                "id": identity,
                "repository": {"full_name": study["repository"]},
                "path": study["workflow"],
                "run_attempt": 1,
                "event": study["event"],
                "conclusion": "success",
                "created_at": start.isoformat(),
                "head_sha": spec["revision"],
                "updated_at": (start + timedelta(seconds=duration + 1)).isoformat(),
            }
            jobs = []
            for job, names in expected.items():
                end = (start + timedelta(seconds=90 if job == "sim" else duration)).isoformat()
                jobs.append(
                    {
                        "name": job,
                        "id": len(jobs),
                        "run_id": identity,
                        "run_attempt": 1,
                        "labels": study["runner"],
                        "started_at": start.isoformat(),
                        "completed_at": end,
                        "head_sha": spec["revision"],
                        "conclusion": "success",
                        "steps": [
                            {
                                "name": name,
                                "conclusion": "success",
                                "started_at": start.isoformat(),
                                "completed_at": end,
                            }
                            for name in names
                        ],
                    }
                )
            row = measure(run, {"jobs": jobs, "total_count": len(jobs)}, spec["workflow_sha256"])
            rows.append(
                row
                | {"inputs": dict(study["inputs"]), "verified_artifacts": list(study["artifacts"])}
            )
        pairs.append(pair)
    return study, rows


def test_wait_runner_cost_and_negative_pairs_stay_distinct():
    study, history = trial([90, -10, 60, 0])
    result = compare(study, list(reversed(history)))
    assert result["decision"] == "keep original schedule"
    assert result["median_seconds_saved"] == 30
    assert result["range_seconds_saved"] == [-10, 90]
    assert (result["wins"], result["losses"], result["ties"]) == (2, 1, 1)
    assert result["candidate"]["slowest_seconds"] == 310
    assert result["control"]["runner_minutes"] == 20
    assert result["candidate"]["runner_minutes"] == 23.67
    assert compare(*trial([70]))["decision"] == "insufficient evidence"
    assert compare(*trial([65, 55]))["decision"] == "review cost and failure controls"


@pytest.mark.parametrize(
    "defect",
    [
        "skip",
        "duplicate",
        "missing",
        "failure",
        "cancelled",
        "inputs",
        "artifact",
        "runner",
        "retry",
        "order",
        "clock",
        "timestamp",
        "impossible duration",
        "unknown last",
        "duplicate step",
        "unexpected failure",
        "revision",
        "workflow",
        "repeat pair",
    ],
)
def test_incomplete_trials_cannot_justify_a_change(defect):
    study, history = trial([100, 100, 100])
    row = history[1]
    job = row["jobs"][1]
    if defect == "skip":
        job["steps"][0]["outcome"] = "skipped"
    elif defect == "duplicate":
        row["jobs"].append(job)
    elif defect == "missing":
        row["jobs"].pop()
    elif defect == "inputs":
        row["inputs"]["cache"] = "warm"
    elif defect == "artifact":
        row["verified_artifacts"].pop()
    elif defect == "runner":
        job["labels"] = ["macos-latest"]
    elif defect == "retry":
        history.append(row | {"attempt": 2})
        row["outcome"] = "failure"
    elif defect == "order":
        study["pairs"].reverse()
        study["pairs"][0], study["pairs"][1] = study["pairs"][1], study["pairs"][0]
    elif defect == "clock":
        row["wait_seconds"] = 1
    elif defect == "timestamp":
        job["finished"] = "no clock information"
    elif defect == "impossible duration":
        job["seconds"] += 1
        row["runner_seconds"] += 1
    elif defect == "unknown last":
        row.pop("last")
    elif defect == "duplicate step":
        job["steps"].append(job["steps"][0] | {"outcome": "skipped"})
    elif defect == "unexpected failure":
        job["steps"].append({"name": "New gate", "outcome": "failure"})
    elif defect in ("revision", "workflow"):
        row[defect] = "stale"
    elif defect == "repeat pair":
        study["pairs"].append(study["pairs"][2])
    else:
        row["outcome"] = defect
    result = compare(study, history)
    assert result["decision"] == "insufficient evidence"
    assert result["excluded"] >= 1
    for pair in result["pairs"]:
        if "excluded" in pair:
            assert "seconds_saved" not in pair
    if defect == "retry":
        assert "1 failure, 2 success" in result["pairs"][0]["excluded"][0]
        attempts = result["pairs"][0]["attempts"]
        assert [r["outcome"] for r in attempts] == ["success", "failure", "success"]
        assert sum(r["runner_seconds"] for r in attempts) == 880


def test_unassigned_runs_and_undefined_job_requirements_prevent_a_comparison():
    study, history = trial([90, 90])
    extra = history[0] | {"run": 99, "outcome": "failure"}
    with pytest.raises(ValueError, match="Unpaired"):
        compare(study, history + [extra])
    study["schedules"]["candidate"]["jobs"]["sim"] = []
    with pytest.raises(ValueError, match="required steps"):
        compare(study, history)
