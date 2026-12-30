"""Exercise the command with a real recording, three merges and an empty history."""

import json
import subprocess
import sys

import pytest

from . import replay_tests
from .conftest import git


@pytest.fixture
def merges(recorded, tmp_path):
    original, _ = recorded
    root = tmp_path / "merged"
    git(tmp_path, "clone", "-q", "--no-local", str(original), str(root))
    git(root, "checkout", "-qb", "replay", "main~4")
    for number, tip in enumerate(("main~3", "main~2", "main"), 1):
        subject = f"Merge pull request #{number} from trial/fix/shop"
        git(root, "merge", "--no-ff", "-qm", subject, tip)
    return root


def arguments(root, recorded, output, *, timed=True):
    original, record = recorded
    base = record.parent
    args = [
        root,
        "--suite",
        "shop",
        "--scope",
        "shop",
        "--run-root",
        "shop",
        "--recorded-root",
        original,
        "--coverage",
        base / "shop.coverage",
        "--json",
        output,
    ]
    if timed:
        args.extend(["--junit", base / "junit.xml", "--reads", base / "reads.json"])
    return list(map(str, args))


def command(*args):
    script = replay_tests.__file__
    run = subprocess.run(
        [sys.executable, script, *args], capture_output=True, text=True, timeout=30
    )
    assert run.returncode == 0, run.stdout + run.stderr
    return run.stdout


def test_replay_cli_writes_the_recorded_local_and_shared_changes(merges, recorded, tmp_path):
    output = tmp_path / "rows.json"
    text = command(*arguments(merges, recorded, output))
    rows = json.loads(output.read_text())
    assert [row["pr"] for row in rows] == [3, 2, 1]
    assert [row["files"] for row in rows] == [2, 1, 1]
    assert [row["body_only"] for row in rows] == [0, 0, 1]
    assert [row["share"] for row in rows] == pytest.approx([1, 2 / 3, 1 / 3])
    assert all(row["missed"] == 0 and row["status"] == "selected" for row in rows)
    assert "pull requests touching the suite's scope: 3" in text


def test_no_matching_merges_replaces_stale_rows_with_an_empty_result(recorded, tmp_path):
    output = tmp_path / "empty.json"
    output.write_text('[{"pr": 5}]')
    text = command(*arguments(recorded[0], recorded, output))
    assert json.loads(output.read_text()) == []
    assert "pull requests touching the suite's scope: 0" in text
    assert "median" not in text


def test_unverified_run_without_durations_never_reports_a_saving(merges, recorded, tmp_path):
    output = tmp_path / "unknown.json"
    text = command(*arguments(merges, recorded, output, timed=False), "--limit", "1")
    [row] = json.loads(output.read_text())
    assert row["pr"] == 3 and row["status"] == "all"
    assert row["time"] is None and row["floor"] is None
    assert "unverified" in text and "under 20%" not in text


def test_checkout_scope_and_recording_identity(merges, recorded, tmp_path):
    output = tmp_path / "root.json"
    args = arguments(merges, recorded, output)
    args[args.index("--scope") + 1] = "."
    replay_tests.main(args)
    assert [r["pr"] for r in json.loads(output.read_text())] == [3, 2, 1]
    valid = output.read_bytes()
    (merges / "shop/pkg/settings.py").write_text("LIMIT = 9\n")
    with pytest.raises(ValueError, match="source differs"):
        replay_tests.main(args)
    assert output.read_bytes() == valid
