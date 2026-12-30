"""Replays must observe the edit, use this invocation's tests and repair the clone."""

from __future__ import annotations

import json
import os
import py_compile
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree

import pytest

SCRIPT = Path(__file__).with_name("plant_faults.py")
FAULT = {"name": "cap", "path": "shop/pkg/settings.py", "old": "LIMIT = 3", "new": "LIMIT = 2"}


@pytest.fixture
def trial(recorded, tmp_path):
    root = Path(shutil.copytree(recorded[0], tmp_path / "copy"))
    shutil.copyfile(recorded[1], root / ".anaxigraph-v2/test-records/shop.json")
    shutil.copyfile(recorded[1].parent / "junit.xml", tmp_path / "passed.xml")
    return root, tmp_path / "trial results"


def run(trial, command, faults=(FAULT,)):
    root, out = trial
    source = out.parent / "edits.json"
    source.write_text(json.dumps(faults))
    return subprocess.run(
        [sys.executable, SCRIPT, root, source, "--run", command, "--out", out],
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_existing_python_cache_cannot_hide_a_same_second_edit(trial, monkeypatch):
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
    root, out = trial
    path = root / FAULT["path"]
    before = path.read_bytes()
    os.utime(path, (1700000000, 1700000000))
    py_compile.compile(
        path, doraise=True, invalidation_mode=py_compile.PycInvalidationMode.TIMESTAMP
    )
    python = shlex.quote(sys.executable)
    command = (
        f"cd shop && {python} -c 'import os; os.utime(\"pkg/settings.py\",(1700000000,1700000000))'"
        f" && {python} -m pytest tests -q --junitxml={{out}}/run.xml"
    )
    result = run(trial, command)
    assert result.returncode == 0, result.stdout + result.stderr
    saved = json.loads((out / "results.json").read_bytes())
    assert saved["cap"]["newly_failing"] == 2
    assert saved["cap"]["missed"] == []
    assert path.read_bytes() == before
    for row in saved.values():
        assert (out / row["reports"] / "run.xml").is_file()


def test_known_failure_does_not_hide_another_case_in_the_same_file(trial):
    _, out = trial
    report = ElementTree.parse(out.parent / "passed.xml")
    label = next(case for case in report.iter("testcase") if case.get("name") == "test_label")
    ElementTree.SubElement(label, "failure")
    report.write(out.parent / "known.xml")
    new = ElementTree.SubElement(
        next(report.iter("testsuite")),
        "testcase",
        classname=label.get("classname"),
        name="test_limit",
    )
    ElementTree.SubElement(new, "failure")
    report.write(out.parent / "new.xml")
    result = run(
        trial,
        "report=known; if grep -q 'LIMIT = 2' shop/pkg/settings.py; then report=new; fi; "
        "cp ../$report.xml {out}/run.xml; exit 1",
    )
    assert result.returncode == 0, result.stderr
    saved = json.loads((out / "results.json").read_bytes())
    assert saved["(no fault)"]["failing_anyway"] == ["shop/tests/test_labels.py"]
    row = saved["cap"]
    assert row["new_cases"] == {"shop/tests/test_labels.py": ["tests.test_labels::test_limit"]}
    assert row["missed"] == ["shop/tests/test_labels.py"]


@pytest.mark.parametrize(
    ("command", "reason"),
    [
        ("true", "no JUnit"),
        ("cp ../passed.xml {out}/ok.xml; exit 2", "exited 2"),
        ("cp ../passed.xml {out}/ok.xml; exit 1", "disagrees"),
        ("echo '<testsuite/>' > {out}/empty.xml", "missing recorded test files"),
    ],
)
def test_invalid_reports_after_the_edit_leave_the_clean_result_and_restore_the_file(
    trial, command, reason
):
    root, out = trial
    source = root / FAULT["path"]
    original = source.read_bytes().replace(b"\n", b"\r\n")
    source.write_bytes(original)
    (out / "cap").mkdir(parents=True)
    shutil.copyfile(out.parent / "passed.xml", out / "cap/stale.xml")
    result = run(
        trial,
        "if grep -q 'LIMIT = 2' shop/pkg/settings.py; then "
        + command
        + "; else cp ../passed.xml {out}/ok.xml; fi",
    )
    assert result.returncode and reason in result.stderr, result.stdout + result.stderr
    assert source.read_bytes() == original
    assert set(json.loads((out / "results.json").read_bytes())) == {"(no fault)"}


def test_cannot_reuse_old_results_or_overwrite_them(trial):
    _, out = trial
    out.mkdir()
    (out / "results.json").write_text("{}")
    result = run(trial, "touch should_not_run")
    assert result.returncode and "Existing results" in result.stderr
    assert (out / "results.json").read_text() == "{}"
    assert not (trial[0] / "should_not_run").exists()


def test_distinct_reports_even_when_two_names_look_the_same_on_disk(trial):
    root, out = trial
    faults = [FAULT | {"name": "cap limit"}, {"name": "cap-limit", "path": "flag", "create": "1"}]
    result = run(trial, "cp ../passed.xml {out}/tests.xml", faults)
    assert result.returncode == 0, result.stderr
    saved = json.loads((out / "results.json").read_bytes())
    assert len({row["reports"] for row in saved.values()}) == 3
    assert not (root / "flag").exists()


def test_duplicate_names_stop_before_running_the_command(trial):
    result = run(trial, "touch should_not_run", [FAULT, FAULT])
    assert result.returncode and "distinct fault names" in result.stderr
    assert not (trial[0] / "should_not_run").exists()


def test_linked_file_is_never_modified(trial):
    root, out = trial
    outside = out.parent / "outside"
    outside.write_text("LIMIT = 3")
    (root / "via_link").symlink_to(outside)
    result = run(trial, "cp ../passed.xml {out}/tests.xml", [FAULT | {"path": "via_link"}])
    assert result.returncode and "inside the clone" in result.stderr
    assert outside.read_text() == "LIMIT = 3"
