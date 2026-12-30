"""Edited examples are optional feedback, never a substitute for affected checks."""

import json
import subprocess
import sys
from pathlib import Path

from .edited_checks import suggest


def _write(root, path, text):
    file = root / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text)


def test_edited_and_full_commands_collect_parameters_and_surface_different_failures(tmp_path):
    before, after = tmp_path / "before", tmp_path / "after"
    path = "tests/test_amount.py"
    source = """import pytest

def test_other_consumer():
    assert 10 == 11

class TestBilling:
    @pytest.mark.parametrize("amount", [1])
    def test_charge(self, amount):
        assert amount == 1
"""
    _write(before, path, source)
    updated = "# comment\n" + source.replace("[1]", "[1, 2]")
    _write(after, path, updated)
    _write(after, "balance_test.py", "def test_total(): assert True\n")
    row = suggest(before, after)
    assert row["edited_pytest"][5:] == [
        "balance_test.py::test_total",
        path + "::TestBilling::test_charge",
    ]
    assert row["files_pytest"][5:] == ["balance_test.py", path]
    for key, failures in [("edited_pytest", 1), ("files_pytest", 2)]:
        command = row[key]
        assert command[:5] == ["python", "-m", "pytest", "-q", "--"]
        run = subprocess.run(
            [sys.executable, *command[1:]], cwd=after, text=True, capture_output=True
        )
        assert run.returncode == 1 and f"{failures} failed, 2 passed" in run.stdout
        assert "test_charge[2]" in run.stdout
        assert ("test_other_consumer" in run.stdout) == (key == "files_pytest")


def test_support_and_removed_paths_do_not_become_empty_or_misleading_commands(tmp_path):
    before, after = tmp_path / "before", tmp_path / "after"
    _write(before, "tests/test_old.py", "def test_old(): pass\n")
    for path, code in {
        "tests/conftest.py": "raise RuntimeError('do not import')",
        "tests/test_data/app.py": "def test_private(): pass",
        "tests/test_helper.py": "def helper():\n    def test_nested(): pass",
        "test_records.py": "@pytest.fixture()\ndef test_item(): pass",
        "test_dupe.py": "def test_duplicate(): pass\ndef test_duplicate(): pass",
        "test_invalid.py": "def test_oops(:",
        "test_bad::node.py": "def test_charge(): pass",
        "@file/test_option.py": "def test_total(): pass",
        "tests/view.test.js": "throw new Error('do not run')",
    }.items():
        _write(after, path, code + "\n")
    run = subprocess.run(
        [sys.executable, "-m", "experiments.real_repository.edited_checks", before, after],
        cwd=Path(__file__).resolve().parents[2],
        capture_output=True,
        check=True,
    )
    row = json.loads(run.stdout)
    assert row["edited_pytest"] is None and row["files_pytest"] is None
    other = row["other_test_paths"]
    assert len(other) == 10
    assert other["tests/test_old.py"] == "absent from candidate map"
    assert (
        other["test_dupe.py"] == other["test_invalid.py"] == "unreadable or ambiguous definitions"
    )
    assert (
        other["test_records.py"]
        == other["tests/test_helper.py"]
        == "no recognized pytest functions"
    )
    assert other["@file/test_option.py"] == other["test_bad::node.py"] == "unsupported pytest path"
    assert "consumers" in row["limits"]


def test_fixture_or_comment_edit_leaves_the_file_check_available(tmp_path):
    before, after = tmp_path / "before", tmp_path / "after"
    test = "async def test_balance(): assert balance > 0\n"
    _write(before, "test_app.py", f"balance = 1\n{test}")
    _write(after, "test_app.py", f"balance = 0\n# comment\n{test}")
    _write(before, "test_broken.py", "def test_total(\n")
    _write(after, "test_broken.py", "def test_total(): pass\n")
    row = suggest(before, after)
    assert row["edited_pytest"] is None
    assert row["files_pytest"][5:] == ["test_app.py", "test_broken.py"]
    assert "cannot compare" in row["other_test_paths"]["test_broken.py"]
    assert row["candidate"] != row["baseline"]


def test_function_edits_keep_missing_ambiguous_and_non_function_inputs_visible(tmp_path):
    from anaxigraph.indexing import IndexSession

    from .edited_checks import function_edits

    before, after = tmp_path / "before", tmp_path / "after"
    _write(before, "billing.py", "def old(): pass\nasync def amount(): return 1\n")
    _write(after, "billing.py", "@cache\nasync def amount(): return 1\ndef new(): pass\n")
    _write(before, "comments.py", "def same(): return 2\n")
    _write(after, "comments.py", "# moved\n\ndef same(): return 2\n")
    _write(after, "invalid.py", "def invalid(: pass\n")
    _write(after, "twice.py", "def same(): pass\ndef same(): pass\n")
    _write(after, "settings.py", "RATE = 2\n")
    _write(before, "removed.py", "def obsolete(): pass\n")
    _write(after, "model.py", "class A:\n    def cost(self): pass\n")
    _write(after, "data.json", "{}")
    _write(after, "extra.py", "def extra(): pass\n")
    session = IndexSession(after)
    graph = session.scan()
    edits = function_edits(before, graph, session.captured_sources(graph.snapshot))
    assert edits["changed"] == ["symbol:billing.py#amount"]
    assert edits["added"] == ["symbol:billing.py#new", "symbol:extra.py#extra"]
    assert edits["removed"] == ["symbol:billing.py#old", "symbol:removed.py#obsolete"]
    assert set(edits["review"]) == {
        "invalid.py",
        "twice.py",
        "settings.py",
        "model.py",
        "data.json",
    }
    assert not edits["partial_capture"]
