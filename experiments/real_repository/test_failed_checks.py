"""Job failures suggest diagnostic commands, without running the checkout or echoing logs."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from . import failed_checks

SOURCE = """import pytest
from pathlib import Path

Path('imported').touch()

class TestAccount:
    @pytest.mark.parametrize("value", [0, 1], ids=["private-id", "passing-id"])
    def test_limit(self, value):
        assert value > 0

def test_other():
    assert False
"""
CASE = "tests/test_account.py::TestAccount::test_limit"
SUMMARY = "================ short test summary info ================"


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "repo"
    (root / "tests").mkdir(parents=True)
    (root / "tests/test_account.py").write_text(SOURCE)
    (root / "test_load.py").write_text("def invalid(:\n")
    (root / "test_ambiguous.py").write_text("def test_it(): pass\ndef test_it(): pass\n")

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=root, text=True).strip()

    git("init", "-q")
    git("add", ".")
    git("-c", "user.name=local", "-c", "user.email=test@example.org", "commit", "-qm", "tests")
    return root, {
        "head_sha": git("rev-parse", "HEAD"),
        "id": 11,
        "run_id": 12,
        "run_attempt": 2,
        "status": "completed",
        "conclusion": "failure",
        "started_at": "2026-12-29T11:00:00Z",
        "completed_at": "2026-12-29T11:05:00Z",
    }


def _log(job, *messages):
    rows = ["[command]/usr/bin/git log -1 --format=%H", job["head_sha"], *messages]
    return "".join(f"2026-12-29T11:00:{n:02}.1053395Z {m}\n" for n, m in enumerate(rows)).encode()


def test_notice_and_summary_suggest_one_command_that_reproduces_the_failure(project, tmp_path):
    root, job = project
    log = _log(
        job,
        f"[unit] Test failed during call at {CASE}",
        "[experiments] tests/test_account.py F.",
        f"[unit] {SUMMARY}",
        f"[unit] FAILED {CASE}[private-id] - sensitive detail",
        f"[unit] FAILED {CASE}[other-id] - private detail",
    )
    info, raw = tmp_path / "job.json", tmp_path / "job.log"
    info.write_text(json.dumps(job))
    raw.write_bytes(log)
    answer = subprocess.check_output(
        [
            sys.executable,
            "-m",
            "experiments.real_repository.failed_checks",
            root,
            "--local",
            info,
            raw,
        ],
        cwd=Path(__file__).resolve().parents[2],
    )
    assert b"private" not in answer and b"sensitive" not in answer
    assert not (root / "imported").exists()
    row = json.loads(answer)
    assert (row["job"], row["run"], row["attempt"]) == (11, 12, 2)
    assert row["cases_pytest"] == ["python", "-m", "pytest", "-q", "--", CASE]
    assert row["files_pytest"][5:] == ["tests/test_account.py"]
    assert row["first_seen"]["kind"] == "notice"
    for key, count in [("cases_pytest", 1), ("files_pytest", 2)]:
        run = subprocess.run(
            [sys.executable, *row[key][1:]], cwd=root, text=True, capture_output=True
        )
        assert run.returncode == 1 and f"{count} failed, 1 passed" in run.stdout
        assert f"FAILED {CASE}[private-id]" in run.stdout


def test_collection_and_ambiguous_definitions_offer_only_the_file(project):
    root, job = project
    log = _log(
        job,
        "Test failed during collect at test_load.py",
        SUMMARY,
        "ERROR test_load.py - SyntaxError",
        "FAILED test_ambiguous.py::test_it",
    )
    row = failed_checks.suggest(root, job, log)
    assert row["cases_pytest"] is None
    assert row["files_pytest"][5:] == ["test_load.py", "test_ambiguous.py"]


def test_unrecognized_output_cannot_create_a_command_or_copy_arguments(project):
    root, job = project
    log = _log(
        job,
        f"FAILED {CASE}",
        "============ FAILURES ============",
        f"Test failed during call at {CASE}",
        SUMMARY,
        "FAILED ../../test_load.py::test_arg",
        "FAILED @args.py::test_arg",
        "FAILED test_absent.py::test_arg",
        "FAILED --help.py::test_arg",
        "FAILED tests/test_account.py::test_other;private",
        "FAILED tests/test_account.py::test_other --private",
    )
    row = failed_checks.suggest(root, job, log)
    assert row["cases_pytest"] is row["files_pytest"] is row["first_seen"] is None
    assert "private" not in json.dumps(row)


def test_late_summary_and_in_progress_preview_are_distinct(project):
    root, job = project
    summary = _log(job, SUMMARY, f"ERROR {CASE}[example]")
    row = failed_checks.suggest(root, job, summary)
    assert row["first_seen"]["kind"] == "summary"
    assert row["cases_pytest"][5:] == [CASE]
    partial = job | {"status": "in_progress", "conclusion": None, "completed_at": None}
    notice = _log(job, f"Test failed during setup at {CASE}")
    row = failed_checks.suggest(root, partial, notice)
    assert row["status"] == "in_progress" and row["cases_pytest"][5:] == [CASE]


@pytest.mark.parametrize(
    "change", ["revision", "log", "multiple", "time", "missing", "dirty", "success", "attempt"]
)
def test_mismatched_or_ambiguous_evidence_stops_before_suggesting(project, change):
    root, job = project
    log = _log(job, SUMMARY, f"FAILED {CASE}")
    if change == "revision":
        job["head_sha"] = "a" * 40
        log = _log(job, SUMMARY, f"FAILED {CASE}")
    elif change == "log":
        log = log.replace(job["head_sha"].encode(), b"1" * 40)
    elif change == "multiple":
        log += _log(job, SUMMARY, f"FAILED {CASE}")
    elif change == "time":
        job["completed_at"] = job["started_at"]
    elif change == "missing":
        log = b""
    elif change == "dirty":
        (root / "tests/test_account.py").write_text(SOURCE + "\n")
    elif change == "success":
        job["conclusion"] = "success"
    else:
        job["run_attempt"] = 0
    with pytest.raises(ValueError):
        failed_checks.suggest(root, job, log)


def test_interleaved_streams_stop_accepting_failure_lines_after_the_summary(project):
    root, job = project
    log = _log(
        job,
        f"[unit] {SUMMARY}",
        f"[experiments] Test failed during teardown at {CASE}",
        "[unit] =============== 1 failed in 1s ================",
        "[unit] FAILED tests/test_account.py::test_other",
        "[experiments] ============== FAILURES ===============",
        "[experiments] Test failed during call at tests/test_account.py::test_other",
    )
    assert failed_checks.suggest(root, job, log)["cases_pytest"][5:] == [CASE]


def test_installed_package_summary_is_independent_of_unit_output(project):
    root, job = project
    log = _log(
        job,
        f"[package] {SUMMARY}",
        "[unit] ========== test session starts ==========",
        f"[package] FAILED {CASE}[private-id]",
        "[unit] FAILED tests/test_account.py::test_other",
        "[package] =========== 1 failed in 2s ===========",
    )
    row = failed_checks.suggest(root, job, log)
    assert row["cases_pytest"][5:] == [CASE]
    assert "installed" in row["limits"]
    assert "private-id" not in json.dumps(row)


def test_github_reads_only_the_named_job_and_its_log(project, monkeypatch):
    root, job = project
    path = "example/project/actions/jobs/11"
    data = {path: json.dumps(job).encode(), path + "/logs": _log(job, SUMMARY, f"FAILED {CASE}")}
    monkeypatch.setattr(failed_checks, "api_bytes", data.pop)
    assert failed_checks.github(root, "example/project", "11") == failed_checks.suggest(
        root, job, _log(job, SUMMARY, f"FAILED {CASE}")
    )
    assert not data
    data[path] = json.dumps(job | {"id": 99}).encode()
    with pytest.raises(ValueError, match="different job"):
        failed_checks.github(root, "example/project", "11")
    for repo, num in [("example/..", "11"), ("owner/project/other", "11"), ("owner/repo", "0")]:
        with pytest.raises(ValueError):
            failed_checks.github(root, repo, num)


def test_a_second_suite_in_one_log_can_add_a_different_case(project):
    root, job = project
    log = _log(
        job,
        SUMMARY,
        f"FAILED {CASE}",
        "========== 1 failed in 1s ==========",
        "========== test session starts ==========",
        "Test failed during call at tests/test_account.py::test_other",
    )
    row = failed_checks.suggest(root, job, log)
    assert row["cases_pytest"][5:] == [CASE, "tests/test_account.py::test_other"]
    assert row["files_pytest"][5:] == ["tests/test_account.py"]


def _progress(job):
    return job | {
        "status": "in_progress",
        "conclusion": None,
        "completed_at": None,
        "steps": [
            {
                "number": 2,
                "name": "Run actions/checkout@v7",
                "status": "completed",
                "conclusion": "success",
            },
            {"number": 3, "name": "Lint", "status": "completed", "conclusion": "success"},
            {"number": 5, "name": "Unit", "status": "completed", "conclusion": "failure"},
            {"number": 7, "name": "Other checks", "status": "in_progress", "conclusion": None},
        ],
    }


def test_github_previews_the_failure_before_an_independent_step_finishes(project, monkeypatch):
    root, job = project
    live = _progress(job)
    path = "example/project/actions/jobs/11"
    summary = _log(job, SUMMARY, f"FAILED {CASE}").splitlines(keepends=True)[2:]
    data = {
        path: json.dumps(live).encode(),
        path + "/steps/2/logs": _log(job).rstrip(),
        path + "/steps/5/logs": b"\xef\xbb\xbf" + b"".join(summary),
    }
    monkeypatch.setattr(failed_checks, "api_bytes", data.pop)
    preview = failed_checks.github(root, "example/project", "11")
    assert not data
    assert preview["status"] == "in_progress" and preview["conclusion"] is None
    assert preview["preview_steps"] == [2, 5] and preview["attempt"] == 2
    assert preview["cases_pytest"][5:] == [CASE]
    live["steps"][2].update(status="in_progress", conclusion=None)
    data[path] = json.dumps(live).encode()
    waiting = failed_checks.github(root, "example/project", "11")
    assert waiting["preview_steps"] == []
    assert waiting["cases_pytest"] is waiting["files_pytest"] is None
    assert "No completed failed step" in waiting["limits"]


@pytest.mark.parametrize(
    "problem", ["other", "missing", "duplicate", "untrusted", "later", "empty", "missing-marker"]
)
def test_incomplete_checkout_or_failure_logs_do_not_produce_a_preview(
    project, monkeypatch, problem
):
    root, job = project
    live = _progress(job)
    checkout = live["steps"][0]
    path = "example/project/actions/jobs/11"
    data = {
        path + "/steps/2/logs": _log(job),
        path + "/steps/5/logs": b"2026-12-29T11:00:04Z Test failed during call at " + CASE.encode(),
    }
    if problem == "other":
        data[path + "/steps/2/logs"] = _log(job | {"head_sha": "a" * 40})
    elif problem == "missing":
        checkout["name"] = "Custom setup"
    elif problem == "duplicate":
        live["steps"].append(checkout.copy())
    elif problem == "untrusted":
        live["steps"][2]["number"] = "../other"
    elif problem == "later":
        checkout["number"] = 6
    elif problem == "empty":
        data[path + "/steps/5/logs"] = b""
    else:
        data[path + "/steps/2/logs"] = b"no marker\n"
        data[path + "/steps/5/logs"] = _log(job, SUMMARY, f"FAILED {CASE}")
    data[path] = json.dumps(live).encode()
    monkeypatch.setattr(failed_checks, "api_bytes", data.pop)
    with pytest.raises(ValueError):
        failed_checks.github(root, "example/project", "11")


def test_first_case_needs_a_known_definition_and_uses_the_log_clock(project):
    root, job = project
    log = _log(
        job,
        "Test failed during collect at test_load.py",
        "Test failed during call at tests/test_account.py::test_missing",
        f"Test failed during call at {CASE}[secret]",
        SUMMARY,
        "FAILED tests/test_account.py::test_other - private values",
    )
    earlier = log.replace(b"11:00:06.", b"11:00:03.")
    result = failed_checks.suggest(root, job, earlier)
    assert result["first_seen"]["timestamp"].startswith("2026-12-29T11:00:02")
    assert result["first_case"] == {
        "kind": "summary",
        "timestamp": "2026-12-29T11:00:03.1053395Z",
        "target": "tests/test_account.py::test_other",
    }
    assert failed_checks.suggest(root, job, log)["first_case"]["target"] == CASE
    assert "secret" not in json.dumps(result) and "private values" not in json.dumps(result)
    unmatched = failed_checks.suggest(root, job, _log(job, SUMMARY, "FAILED test_load.py"))
    assert unmatched["first_seen"] and unmatched["first_case"] is None
