"""Replay reuse proposals against committed inputs, including hidden failures and late results."""

import hashlib
import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta

import pytest

from .ci_reuse import replay

WORKFLOW = ".github/workflows/ci.yml"
STEPS = "name: CI\n"


def git(root, *args):
    return subprocess.check_output(
        ["git", "-C", root, "-c", "user.name=Test", "-c", "user.email=t@example.org", *args],
        text=True,
    ).strip()


@pytest.fixture
def history(tmp_path):
    git(tmp_path, "init", "-q", "-b", "main")

    def push(number, path, body, outcome="success"):
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body)
        git(tmp_path, "add", ".")
        git(tmp_path, "commit", "-qm", f"Change {number}")
        start = datetime(2026, 1, 1, tzinfo=UTC) + timedelta(minutes=number)
        end = (start + timedelta(seconds=30)).isoformat()
        return dict(
            repository="org/shop",
            head_repository="org/shop",
            branch="main",
            workflow=WORKFLOW,
            workflow_sha256=hashlib.sha256((tmp_path / WORKFLOW).read_bytes()).hexdigest(),
            revision=git(tmp_path, "rev-parse", "HEAD"),
            event="push",
            run=number,
            attempt=1,
            outcome=outcome,
            created=start.isoformat(),
            finished=end,
            workflow_seconds=32,
            wait_seconds=30,
            runner_seconds=29,
            first_failed_step=None,
            jobs=[dict(name="Test", labels=["ubuntu"], outcome=outcome, finished=end)],
        )

    (tmp_path / "src").mkdir()
    (tmp_path / "src/app.py").write_text("raise AssertionError('do not execute')\n")
    first = push(1, WORKFLOW, STEPS)
    return first, push


def test_real_git_tree_and_omitted_test_reveal_a_false_pass(tmp_path, history):
    first, push = history
    second = push(2, "tests/check.py", "assert False", "failure")
    third = push(3, "tests/check.py", "assert True")
    assert replay(tmp_path, [first, second, third])["matches"] == []
    report = replay(tmp_path, [third, first, second], inputs=["src"])
    assert report["runs"] == 3 and report["failures_after_pass"] == 1
    assert report["observed_runner_seconds"] == 29
    assert report["blocked"] == {"prior_result": 1}
    (hit,) = report["matches"]
    assert (hit["prior"], hit["run"], hit["outcome"]) == (1, 2, "failure")
    assert hit["changed"] == ["tests"]
    assert report["measured_saving_seconds"] is None


@pytest.mark.parametrize("path", ["tests/list", "uv.lock", "policy.yml", "build.sh", "src/a.py"])
def test_default_covers_tracked_inputs(tmp_path, history, path):
    first, push = history
    assert replay(tmp_path, [first, push(2, path, "new")])["blocked"] == {"inputs_changed": 1}


def test_do_not_treat_a_missing_result_as_a_pass_or_zero_cost(tmp_path, history):
    first, push = history
    second = push(2, "docs/guide", "add", None)
    second.update(finished=None, workflow_seconds=None, runner_seconds=None, wait_seconds=None)
    third = push(3, "docs/guide", "change")
    report = replay(tmp_path, [first, second, third], exclude=["docs"])
    assert report["matched_outcomes"] == {"unfinished": 1}
    assert report["observed_runner_seconds"] is None
    assert report["blocked"] == {"prior_result": 1}


def test_reject_ambiguous_push_order_and_unknown_exclusions(tmp_path, history):
    first, push = history
    second = push(2, "docs/guide", "new")
    with pytest.raises(ValueError, match="exclusions"):
        replay(tmp_path, [first, second], exclude=["doc"])
    with pytest.raises(ValueError, match="order"):
        replay(tmp_path, [first, second | {"created": first["created"]}])


@pytest.mark.parametrize("change", ["late", "rerun", "cancelled", "job", "runner", "workflow"])
def test_matching_package_does_not_establish_a_reusable_success(tmp_path, history, change):
    first, push = history
    second = push(2, WORKFLOW if change == "workflow" else "docs/notes", "updated")
    rows = [first, second]
    if change == "late":
        first["workflow_seconds"] = 60
    elif change == "rerun":
        rows.append(first | {"attempt": 2, "outcome": "failure"})
    elif change == "cancelled":
        first["jobs"][0]["outcome"] = "cancelled"
    elif change == "job":
        second["jobs"][0]["name"] = "Different"
    elif change == "runner":
        second["jobs"][0]["labels"] = ["other"]
    report = replay(tmp_path, rows, inputs=["src"])
    assert report["matches"] == [] and sum(report["blocked"].values()) == 1


@pytest.mark.parametrize(
    "field,value",
    [
        ("revision", "HEAD"),
        ("workflow_sha256", "a" * 64),
        ("event", "pull_request"),
        ("branch", "other"),
        ("head_repository", "fork/shop"),
        ("repository", "other/repo"),
        ("attempt", 2),
    ],
)
def test_unrelated_or_unverified_evidence_is_rejected(tmp_path, history, field, value):
    first, push = history
    second = push(2, "docs/notes", "new")
    with pytest.raises(ValueError):
        replay(tmp_path, [first, second | {field: value}])


def test_replay_cli_reads_commits_without_checking_them_out(tmp_path, history):
    first, push = history
    second = push(2, "docs/notes", "new")
    log = tmp_path / "history.json"
    log.write_text(json.dumps([first, second]))
    (tmp_path / "src/app.py").write_text("uncommitted")
    before = git(tmp_path, "status", "--porcelain")
    observed = subprocess.check_output(
        [
            sys.executable,
            "-m",
            "experiments.real_repository.ci_reuse",
            tmp_path,
            log,
            "--exclude",
            "docs",
        ]
    )
    assert json.loads(observed)["matches"][0]["changed"] == ["docs"]
    assert git(tmp_path, "status", "--porcelain") == before
    assert git(tmp_path, "rev-parse", "HEAD") == second["revision"]
    with pytest.raises(ValueError):
        replay(tmp_path, [first, second], inputs=["missing"])
