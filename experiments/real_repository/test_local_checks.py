"""Inspect literal checks before a push, including edits without a GitHub job."""

import json
import subprocess
import sys

import pytest

from .conftest import git
from .local_checks import suggest

WORKFLOW = ".github/workflows/ci.yml"


def _write(root, text, path=WORKFLOW):
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text)
    return target


def test_cli_uses_the_edited_workflow_without_running_it(tmp_path):
    source = "jobs:\n  project:\n    steps:\n      - run: mypy\n"
    path = _write(tmp_path, source)
    _write(tmp_path, "open('executed', 'w').close()\n", "scripts/quality.py")
    git(tmp_path, "init", "-q")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "ci")
    before = suggest(tmp_path, WORKFLOW)
    path.write_text(
        source
        + """      - run: .venv/bin/ruff check .
      - if: always()
        run: python scripts/quality.py
      - run: mypy
"""
    )
    cmd = [
        sys.executable,
        "-m",
        "experiments.real_repository.local_checks",
        str(tmp_path),
        WORKFLOW,
    ]
    after = json.loads(subprocess.check_output(cmd))
    assert before["revision"] == after["revision"]
    assert not before["dirty"] and after["dirty"]
    assert before["snapshot_id"] != after["snapshot_id"]
    assert not (tmp_path / "executed").exists()
    assert [(s["line"], s.get("argv")) for s in after["steps"]] == [
        (4, ["mypy"]),
        (5, [".venv/bin/ruff", "check", "."]),
        (6, ["python", "scripts/quality.py"]),
        (8, ["mypy"]),
    ]
    assert after["steps"][2]["conditional"]
    assert not after["steps"][0]["conditional"]


def test_indirection_points_to_a_file_for_inspection_only(tmp_path):
    _write(
        tmp_path,
        """jobs:
  test:
    strategy: {matrix: {python: [3.11, 3.12]}}
    steps:
      - uses: actions/checkout@v7
      - run: tox run -e ${{ matrix.python }}
      - run: tox run -e typing
      - run: scripts/check
      - run: scripts/test
  shared:
    uses: ./.github/workflows/other.yml
""",
    )
    _write(tmp_path, "[testenv:typing]\ncommands = mypy\n", "tox.ini")
    _write(tmp_path, "#!/bin/sh\nexit 1\n", "scripts/check")
    report = suggest(tmp_path, WORKFLOW)
    assert all(not s.get("argv") and s["reason"] for s in report["steps"])
    assert [s.get("inspect") for s in report["steps"]] == [
        None,
        None,
        "tox.ini",
        "scripts/check",
        None,
        None,
    ]
    assert report["steps"][1]["matrix"]
    assert report["partial_evidence"]


def test_no_command_from_unsafe_or_unresolved_inputs(tmp_path):
    _write(
        tmp_path,
        """jobs:
  private_value:
    defaults:
      run: {working-directory: lib}
    steps:
      - run: mypy
      - run: ruff check --fix .
        working-directory: .
  other:
    steps:
      - run: ruff check ${{ secrets.private_value }}
      - run: .venv/bin/ruff check . && publish
      - run: .venv/bin/ruff check missing
      - run: .venv/bin/../ruff check .
      - run: [mypy]
      - run: scripts/check
      - run: mypy
        uses: owner/action@v1
      - run: |
          ruff check .
          echo private_value
""",
    )
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts/check").symlink_to(tmp_path / WORKFLOW)
    report = suggest(tmp_path, WORKFLOW)
    assert len(report["steps"]) == 10
    assert all(s["reason"] and not s.get("inspect") and not s.get("argv") for s in report["steps"])
    assert "private_value" not in json.dumps(report)
    assert report["partial_evidence"]


def test_truncation_is_explicit_even_when_earlier_steps_can_be_used(tmp_path):
    jobs = "  first:\n    steps:\n" + "      - run: mypy\n" * 21
    jobs += "".join(f"  j{i}:\n    steps: [{{run: mypy}}]\n" for i in range(30))
    _write(tmp_path, "jobs:\n" + jobs)
    report = suggest(tmp_path, WORKFLOW)
    assert report["partial_evidence"]
    assert report["jobs_omitted"] == report["steps_omitted_in_listed_jobs"] == 1
    assert len(report["steps"]) == 49


@pytest.mark.parametrize("path", ["../elsewhere.yml", WORKFLOW, ".github/workflows/secret.yml"])
def test_unavailable_ambiguous_or_redacted_workflow_fails_closed(tmp_path, path):
    _write(tmp_path, "jobs: {}\njobs: {}\n")
    with pytest.raises(ValueError):
        suggest(tmp_path, path)


def _type_advice(root, callers):
    from anaxigraph.indexing.discovery import discover

    from .local_checks import caller_types

    return caller_types(discover(root, ())[0], set(callers))


def test_mypy_keeps_paths_distinct_and_prioritizes_non_test_callers(tmp_path):
    config = _write(tmp_path, '[tool.mypy]\nfiles = ["app", "run.py"]\n', "pyproject.toml")
    callers = [
        "run.py",
        "app/other.py",
        "apple/shop.py",
        "test_a.py",
        "a.py",
        "b.py",
        "c.py",
        "docs.md",
        "password.py",
        "bad name.py",
    ]
    for path in callers:
        _write(tmp_path, "raise RuntimeError('do not execute')\n", path)
    row = _type_advice(tmp_path, callers)
    assert row["outside"] == 7 and row["test_paths_outside"] == 1
    assert row["unsupported"] == 2
    assert row["additional"] == ["a.py", "apple/shop.py", "b.py"]
    assert row["argv"][3:] == ["app", "run.py", *row["additional"]]
    assert "password" not in json.dumps(row)
    config.write_text('[tool.mypy]\nfiles = ["."]\n')
    row = _type_advice(tmp_path, callers)
    assert row["outside"] == 0 and row["argv"] is None


@pytest.mark.parametrize(
    "setting",
    [
        'files = "main.py"',
        "files = []",
        'files = ["*.py"]',
        'files = ["../main.py"]',
        'files = ["main.py", 1]',
        'files = ["main.py"]\nmodules = ["other"]',
        'files = ["main.py"]\npackages = ["api"]',
        'files = ["main.py"]\nplugins = ["bad"]',
        'files = ["missing.py"]',
        'files = ["password.py"]',
        'files = ["main.py", "extra.py --help"]',
        'files = ["main.py"]\nfiles = ["other.py"]',
        'files = ["--help"]',
    ],
)
def test_mypy_unsafe_ambiguous_or_unmapped_targets_give_no_command(tmp_path, setting):
    _write(tmp_path, "[tool.mypy]\n" + setting, "pyproject.toml")
    for path in ["main.py", "password.py", "other.py", "extra.py --help", "--help"]:
        _write(tmp_path, "pass", path)
    row = _type_advice(tmp_path, ["other.py"])
    assert row["argv"] is None and row["reason"]
    assert "password" not in json.dumps(row)


def test_mypy_needs_an_unchanged_manifest_without_a_competing_config(tmp_path):
    from anaxigraph.indexing.discovery import discover

    from .local_checks import caller_types

    for path in ["core.py", "extra.py"]:
        _write(tmp_path, "pass", path)
    name = "pyproject.toml"
    config = _write(tmp_path, '[tool.mypy]\nfiles = ["core.py"]\n', name)
    snapshot = discover(tmp_path, ())[0]
    config.write_text('[tool.mypy]\nfiles = ["."]\n')
    assert caller_types(snapshot, {"extra.py"})["argv"] is None
    config.write_text('[tool.mypy]\nfiles = ["core.py"]\n')
    _write(tmp_path, "[mypy]\nfiles = extra.py\n", ".mypy.ini")
    assert _type_advice(tmp_path, ["extra.py"])["argv"] is None
