"""Keep test work, runner occupancy and developer wait separate."""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from datetime import UTC, datetime, timedelta

import pytest

from . import ci_test_cost
from .ci_test_cost import estimate, github_sample

FILE = "tests/test_invoice.py"
REVIEW = {
    "repository": "org/project",
    "workflow": ".github/workflows/checks.yml",
    "sha256": "c" * 64,
    "step": "Run checks",
    "suite": "unit",
    "jobs": {
        "A": {"python": "3.11", "peers": ["integration"]},
        "B": {"python": "3.12", "peers": ["integration"]},
        "Lint": None,
    },
}


def at(second):
    return (datetime(2026, 1, 1, tzinfo=UTC) + timedelta(seconds=second)).isoformat()


def sample(lint=90, identity=100):
    run = {
        "repository": {"full_name": REVIEW["repository"]},
        "id": identity,
        "head_sha": "b" * 40,
        "path": REVIEW["workflow"],
        "run_attempt": 1,
        "event": "push",
        "conclusion": "success",
        "created_at": at(0),
        "updated_at": at(120),
    }
    jobs, reports = [], []
    for i, (job, finish, unit, peer, cost) in enumerate(
        [("A", 100, 90, 78, 50), ("B", 98, 75, 70, 10), ("Lint", lint, 0, 0, 0)]
    ):
        steps = []
        job_id = identity * 10 + i
        jobs.append(
            {
                "id": job_id,
                "name": job,
                "head_sha": run["head_sha"],
                "run_id": identity,
                "run_attempt": 1,
                "labels": ["ubuntu-latest"],
                "created_at": at(0),
                "started_at": at(0),
                "completed_at": at(finish),
                "conclusion": "success",
                "steps": steps,
            }
        )
        if job == "Lint":
            continue
        steps.append(
            {
                "name": "Run checks",
                "started_at": at(0),
                "completed_at": at(unit),
                "conclusion": "success",
            }
        )
        reports.append(
            {
                "job_id": job_id,
                "finished_after_seconds": {"unit": unit, "integration": peer},
                "record": {
                    "suite": "unit",
                    "format": "anaxigraph-test-record-v2",
                    "revision": run["head_sha"],
                    "provenance": {
                        "status": "verified",
                        "run_id": f"{job_id:032x}",
                        "environment": {"python": REVIEW["jobs"][job]["python"] + ".1"},
                    },
                    "failed": [],
                    "failed_cases": {},
                    "tests": [FILE],
                    "files": {FILE: "d" * 64},
                    "seconds": [cost],
                },
            }
        )
    return {
        "attempt": {
            "run": run,
            "jobs": {"total_count": 3, "jobs": jobs},
            "workflow_sha256": REVIEW["sha256"],
        },
        "reports": reports,
    }


def test_other_suites_limit_each_job_then_the_next_finisher_limits_the_wait():
    result = estimate(REVIEW, [sample()])
    assert result["runner_inputs"] is None
    assert result["observed_median_wait_s"] == 100
    assert result["measured_saving_s"] is None
    # A can save only 12 of 25 s, B saves 5 but started 2 s ahead at the finish.
    assert result["files"] == [
        {
            "path": FILE,
            "modelled_test_reduction_s": 30,
            "modelled_runner_reduction_s": 17,
            "modelled_wait_reduction_s": 7,
            "runs_finishing_sooner": 1,
        }
    ]


def test_earlier_target_accounts_for_the_next_job_and_its_second_suite():
    report = estimate(REVIEW, [sample()], earlier=10)
    target = report.pop("wait_target")
    assert report == estimate(REVIEW, [sample()])
    assert target["earlier_s"] == 10
    assert target["runs"] == [
        {
            "run": 100,
            "target_wait_s": 90,
            "jobs": {
                "A": {"earlier_s": 10, "suites": {"unit": 10}, "outside_suites_s": 0},
                "B": {
                    "earlier_s": 8,
                    "suites": {"unit": 8, "integration": 3},
                    "outside_suites_s": 0,
                },
            },
        }
    ]


def test_target_keeps_unmeasured_jobs_and_counts_every_tied_suite_once_per_run():
    a, b = sample(lint=99), sample(lint=110, identity=101)
    a["reports"][0]["finished_after_seconds"].update(unit=91, integration=91)
    target = estimate(REVIEW, [a, b], earlier=10)["wait_target"]
    first, second = target["runs"]
    assert first["jobs"]["A"]["suites"] == {"unit": 10, "integration": 10}
    assert first["jobs"]["Lint"] == {"earlier_s": 9, "suites": {}, "outside_suites_s": 9}
    assert second["jobs"] == {"Lint": {"earlier_s": 10, "suites": {}, "outside_suites_s": 10}}
    assert target["suite_runs"] == {"unit": 1, "integration": 1}
    assert target["multiple_suite_runs"] == 1
    assert target["other_work_runs"] == 2


def test_target_earlier_than_the_step_start_requires_changes_elsewhere():
    row = sample()
    job = row["attempt"]["jobs"]["jobs"][1]
    job["steps"][0].update(started_at=at(20), completed_at=at(95))
    target = estimate(REVIEW, [row], earlier=80)["wait_target"]
    # B ends two seconds earlier, but 78 seconds cannot come from a 75 second step.
    assert target["runs"][0]["jobs"]["B"] == {
        "earlier_s": 78,
        "suites": {"unit": 78, "integration": 73},
        "outside_suites_s": 3,
    }


@pytest.mark.parametrize("earlier", [True, 0, -1, 0.5, float("inf"), 101, 10**400])
def test_target_requires_positive_whole_seconds_within_the_recorded_wait(earlier):
    with pytest.raises(ValueError, match="seconds"):
        estimate(REVIEW, [sample()], earlier=earlier)


def test_feedback_starts_at_workflow_creation_and_compares_jobs_within_each_push():
    first, second = sample(), sample(lint=110, identity=101)
    b = second["attempt"]["jobs"]["jobs"][1]
    b["started_at"] = at(11)
    b["steps"][0].update(started_at=at(20), completed_at=at(95))
    review = REVIEW | {"jobs": REVIEW["jobs"] | {"B": {"python": "3.12", "peers": ["drift"]}}}
    for data in (first, second):
        offsets = data["reports"][1]["finished_after_seconds"]
        offsets["drift"] = offsets.pop("integration")
    result = estimate(review, [first, second])["suite_feedback"]
    # First unit results came from B at 75 and A at 90. Lint finished last on push two.
    assert result["unit"] == {
        "jobs": ["A", "B"],
        "median_first_s": 82.5,
        "median_all_s": 92.5,
        "last_on_final_job_runs": 1,
    }
    assert result["drift"] == {
        "jobs": ["B"],
        "median_first_s": 80,
        "median_all_s": 80,
        "last_on_final_job_runs": 0,
    }
    assert result["integration"]["jobs"] == ["A"]


def test_ties_count_once_per_suite_and_rounded_reports_stop_at_step_end():
    data = sample()
    data["attempt"]["jobs"]["jobs"][1]["completed_at"] = at(100)
    data["reports"][0]["finished_after_seconds"].update(unit=91, integration=91)
    result = estimate(REVIEW, [data])["suite_feedback"]
    assert result["unit"]["median_all_s"] == 90
    assert result["unit"]["last_on_final_job_runs"] == 1
    assert result["integration"]["last_on_final_job_runs"] == 1


def test_step_cannot_begin_before_the_workflow():
    data = sample()
    data["attempt"]["run"]["created_at"] = at(1)
    with pytest.raises(ValueError, match="before"):
        estimate(REVIEW, [data])


def test_runner_inputs_match_every_measured_job_and_run():
    inputs = {"scripts/check.sh": "1" * 64, "uv.lock": "2" * 64}
    review = dict(REVIEW, runner_inputs=inputs)
    samples = [sample(), sample(identity=101)]
    for data in samples:
        for report in data["reports"]:
            files = report["record"]["files"]
            files.update(inputs)
            files[review["workflow"]] = review["sha256"]
    assert estimate(review, samples)["runner_inputs"] == inputs
    for path in (*inputs, review["workflow"]):
        previous = files.pop(path)
        with pytest.raises(ValueError, match=path):
            estimate(review, samples)
        files[path] = "3" * 64
        with pytest.raises(ValueError, match=path):
            estimate(review, samples)
        files[path] = previous


def test_conflicting_workflow_in_record_invalidates_even_an_older_review():
    data = sample()
    data["reports"][0]["record"]["files"][REVIEW["workflow"]] = "a" * 64
    with pytest.raises(ValueError, match=REVIEW["workflow"]):
        estimate(REVIEW, [data])


@pytest.mark.parametrize(
    "inputs",
    [
        None,
        "run.sh",
        {},
        {"run.sh": "unknown"},
        {"run.sh": 1},
        {REVIEW["workflow"]: REVIEW["sha256"]},
        *[{path: "a" * 64} for path in ("", ".", "../run", "./run", "/run", "ci//run", "ci\\run")],
    ],
)
def test_invalid_runner_inputs_cannot_downgrade_a_review(inputs):
    with pytest.raises(ValueError, match="runner_inputs"):
        estimate(dict(REVIEW, runner_inputs=inputs), [sample()])


def test_required_unaffected_work_and_ties_can_erase_the_entire_wait_reduction():
    samples = [sample(), sample(100, 101), sample(110, 102)]
    (row,) = estimate(REVIEW, samples)["files"]
    assert row["modelled_runner_reduction_s"] == 17
    assert row["modelled_wait_reduction_s"] == 0
    assert row["runs_finishing_sooner"] == 1


def test_files_absent_from_a_runner_stay_explicitly_unranked():
    data = sample()
    data["reports"][0]["record"].update(
        tests=["tests/test_tax.py"], files={"tests/test_tax.py": "f" * 64}
    )
    result = estimate(REVIEW, [data])
    assert result["files"] == [] and result["excluded_files"] == [FILE, "tests/test_tax.py"]


def test_later_peer_makes_the_measured_suite_irrelevant_to_finish_time():
    data = sample()
    data["reports"][0]["finished_after_seconds"] = {"unit": 85, "integration": 90}
    (row,) = estimate(REVIEW, [data], fraction=0.1)["files"]
    assert row["modelled_wait_reduction_s"] == 0
    assert row["modelled_runner_reduction_s"] == 1


@pytest.mark.parametrize(
    "fault",
    [
        "missing",
        "duplicate",
        "runtime",
        "unverified",
        "foreign",
        "failed",
        "zero files",
        "repeated",
        "absent file",
        "negative",
        "parallel",
        "nan",
        "missing peer",
        "missing timing",
        "wrong clock",
        "extra job",
        "retry",
        "failed step",
        "different workflow",
        "repeat run",
    ],
)
def test_incomplete_or_unmatched_inputs_cannot_create_an_opportunity(fault):
    data = sample()
    samples = [data]
    report = data["reports"][0]
    record = report["record"]
    job = data["attempt"]["jobs"]["jobs"][0]
    if fault == "missing":
        data["reports"].pop()
    elif fault == "duplicate":
        data["reports"].append(report)
    elif fault == "runtime":
        record["provenance"]["environment"]["python"] = "3.12.0"
    elif fault == "unverified":
        record["provenance"]["status"] = "unverified"
    elif fault == "foreign":
        record["revision"] = "0" * 40
    elif fault == "failed":
        record["failed_cases"] = {FILE: ["test_bill"]}
    elif fault == "zero files":
        record.update(tests=[], seconds=[])
    elif fault == "repeated":
        record.update(tests=[FILE, FILE], seconds=[3, 4])
    elif fault == "absent file":
        record["files"] = {}
    elif fault == "negative":
        record["seconds"] = [-1]
    elif fault == "parallel":
        record["seconds"] = [120]
    elif fault == "nan":
        record["seconds"] = [float("nan")]
    elif fault == "missing peer":
        report["finished_after_seconds"].pop("integration")
    elif fault == "missing timing":
        record["seconds"] = []
    elif fault == "wrong clock":
        report["finished_after_seconds"]["unit"] = 120
    elif fault == "extra job":
        job["name"] = "Unreviewed"
    elif fault == "retry":
        data["attempt"]["run"]["run_attempt"] = job["run_attempt"] = 2
    elif fault == "failed step":
        job["steps"][0]["conclusion"] = "failure"
    elif fault == "different workflow":
        data["attempt"]["workflow_sha256"] = "f" * 64
    else:
        samples.append(data)
    with pytest.raises(ValueError):
        estimate(REVIEW, samples)


def test_whole_suite_recomputes_overlap_instead_of_adding_file_reductions():
    data = sample()
    for report in data["reports"]:
        record = report["record"]
        record["tests"].append("tests/test_other.py")
        record["files"]["tests/test_other.py"] = "e" * 64
        record["seconds"].append(12)
    result = estimate(REVIEW, [data])
    assert result["whole_suite"]["modelled_test_reduction_s"] == 42
    assert result["whole_suite"]["modelled_runner_reduction_s"] == 17
    assert result["whole_suite"]["modelled_wait_reduction_s"] == 7
    assert sum(row["modelled_wait_reduction_s"] for row in result["files"]) == 13


@pytest.mark.parametrize("fraction", [False, 0, 1, -0.1, float("inf"), float("nan")])
def test_scenarios_require_a_partial_speedup(fraction):
    with pytest.raises(ValueError, match="fraction"):
        estimate(REVIEW, [sample()], fraction)


@pytest.fixture
def hosted(monkeypatch):
    data = sample()
    attempt = data["attempt"]
    attempt["run"]["repository"]["id"] = 17
    spec = {
        name: job | {"artifact": f"tests-{name}"} if job else None
        for name, job in REVIEW["jobs"].items()
    }
    review = REVIEW | {"jobs": spec}
    responses = {}
    listing = {"total_count": 2, "artifacts": []}
    path = "org/project/actions"
    for i, report in enumerate(data["reports"]):
        blob = io.BytesIO()
        with zipfile.ZipFile(blob, "w") as archive:
            archive.writestr("unit.json", json.dumps(report["record"]))
        archive = blob.getvalue()
        listing["artifacts"].append(
            {
                "id": 5 + i,
                "name": "tests-" + "AB"[i],
                "size_in_bytes": len(archive),
                "digest": "sha256:" + hashlib.sha256(archive).hexdigest(),
                "expired": False,
                "workflow_run": {"id": 100, "repository_id": 17, "head_sha": "b" * 40},
            }
        )
        responses[f"{path}/artifacts/{5 + i}/zip"] = archive
        responses[f"{path}/jobs/{report['job_id']}/logs"] = "".join(
            f"2026-12-29T20:11:11.0000Z {suite} finished after {end} seconds with exit code 0\r\n"
            for suite, end in report["finished_after_seconds"].items()
        ).encode()
    attempts = [attempt]

    def fetch(route):
        if route == f"{path}/runs/100/artifacts?per_page=100":
            return json.dumps(listing).encode()
        return responses[route]

    monkeypatch.setattr(ci_test_cost, "fetch_attempts", lambda *_: attempts)
    monkeypatch.setattr(ci_test_cost, "api_bytes", fetch)
    return review, data, attempts, listing, responses


def test_hosted_report_matches_offline_replay(hosted):
    review, data, *_ = hosted
    fetched = github_sample(review, 100)
    assert fetched == data
    assert estimate(review, [fetched])["files"][0]["modelled_wait_reduction_s"] == 7


@pytest.mark.parametrize(
    "problem",
    [
        "retry",
        "wrong run",
        "wrong source",
        "wrong project",
        "digest",
        "expired",
        "missing artifact",
        "partial page",
        "duplicate artifact",
        "wrong member",
        "failed report",
        "duplicate report",
        "empty report",
    ],
)
def test_github_reports_are_bound_to_one_attempt_and_checked_before_use(hosted, problem):
    review, _, attempts, listing, responses = hosted
    artifact = listing["artifacts"][0]
    log = "org/project/actions/jobs/1000/logs"
    if problem == "retry":
        attempts.append(attempts[0])
    elif problem == "wrong run":
        artifact["workflow_run"]["id"] += 1
    elif problem == "wrong source":
        artifact["workflow_run"]["head_sha"] = "a" * 40
    elif problem == "wrong project":
        artifact["workflow_run"]["repository_id"] += 1
    elif problem == "digest":
        artifact["digest"] = "sha256:" + "0" * 64
    elif problem == "expired":
        artifact["expired"] = True
    elif problem == "missing artifact":
        artifact["name"] = "another-job"
    elif problem == "partial page":
        listing["total_count"] += 1
    elif problem == "duplicate artifact":
        listing["artifacts"].append(artifact)
        listing["total_count"] += 1
    elif problem == "wrong member":
        review["suite"] = "other"
    elif problem == "failed report":
        responses[log] = responses[log].replace(b"exit code 0", b"exit code 1")
    elif problem == "duplicate report":
        responses[log] *= 2
    else:
        responses[log] = b""
    with pytest.raises(ValueError):
        github_sample(review, 100)


def test_cli_replays_local_reports_and_stops_on_a_gap(tmp_path, monkeypatch, capsys):
    path = tmp_path / "offline.json"
    data = sample()
    path.write_text(json.dumps({"review": REVIEW, "samples": [data]}))
    monkeypatch.setattr("sys.argv", ["ci_test_cost", str(path), "--fraction", "0.1"])
    ci_test_cost.main()
    assert json.loads(capsys.readouterr().out) == estimate(REVIEW, [data], 0.1)
    monkeypatch.setattr("sys.argv", ["ci_test_cost", str(path), "--earlier", "10"])
    ci_test_cost.main()
    assert json.loads(capsys.readouterr().out) == estimate(REVIEW, [data], earlier=10)
    data["reports"].pop()
    path.write_text(json.dumps({"review": REVIEW, "samples": [data]}))
    with pytest.raises(SystemExit) as stopped:
        ci_test_cost.main()
    assert stopped.value.code == 2
    captured = capsys.readouterr()
    assert not captured.out and "one report per measured job" in captured.err


def test_cli_fetches_only_the_named_github_runs(tmp_path, monkeypatch, capsys, hosted):
    review, data, *_ = hosted
    path = tmp_path / "review.json"
    path.write_text(json.dumps({"review": review}))
    monkeypatch.setattr(
        "sys.argv", ["ci_test_cost", str(path), "--github", "100", "--earlier", "5"]
    )
    ci_test_cost.main()
    assert json.loads(capsys.readouterr().out) == estimate(review, [data], earlier=5)
