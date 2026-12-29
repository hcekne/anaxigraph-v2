"""Replay patches in a second, non-matrix pipeline. The parser never starts the commands."""

import hashlib
import subprocess
import sys

import pytest
import yaml

from .ci_proposal import propose

PATH = ".github/workflows/check.yml"
WORKFLOW = """name: Checks
on: push
permissions:
  contents: read
jobs:
  check:
    name: Check docs
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - name: Build
        run: python build.py
      - name: Validate links
        run: python links.py
      - name: Save report
        if: always()
        uses: actions/upload-artifact@v6
        with:
          name: link-report
          path: reports/links.json
          if-no-files-found: warn
      - name: Check build
        run: python validate.py
"""


def checkout(root, source=WORKFLOW):
    path = root / PATH
    path.parent.mkdir(parents=True)
    path.write_text(source)
    review = {
        "workflow": PATH,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "repository": "org/docs",
        "job": "check",
        "setup_steps": 1,
        "new_job": "links",
        "name": "Links",
        "move": "Validate links",
        "independence": "Links are read from Markdown in the checkout. Only the last step reads the build.",
    }
    history = [
        {
            "workflow": PATH,
            "workflow_sha256": review["sha256"],
            "repository": "org/docs",
            "outcome": "success",
            "run": 1,
            "attempt": 1,
            "revision": "c" * 40,
            "runner_seconds": 90,
            "wait_seconds": 95,
            "workflow_seconds": 96,
            "last": ["Check docs"],
            "jobs": [
                {
                    "name": "Check docs",
                    "outcome": "success",
                    "steps": [{"name": "Validate links", "outcome": "success", "seconds": 30}],
                }
            ],
        }
    ]
    return path, review, history


def apply(root, diff, *options):
    subprocess.run(["git", "apply", *options, "-"], input=diff, cwd=root, text=True, check=True)


def test_propose_apply_execute_repeat_and_undo(tmp_path, monkeypatch):
    path, review, history = checkout(tmp_path)
    for name, body in {
        "build": "from pathlib import Path\nPath('site').touch()",
        "validate": "from pathlib import Path\nassert Path('site').exists()",
        "links": "from pathlib import Path\nassert not Path('site').exists()\nPath('reports').mkdir()\nPath('reports/links.json').write_text('{}')",
    }.items():
        (tmp_path / (name + ".py")).write_text(body)
    monkeypatch.chdir(tmp_path)
    offered = propose(tmp_path, review, history)
    assert offered["status"] == "proposed"
    assert not (tmp_path / "site").exists()
    assert not (tmp_path / "reports").exists()
    assert path.read_text() == WORKFLOW
    apply(tmp_path, offered["patch"])
    edited = yaml.load(path.read_text(), Loader=yaml.BaseLoader)
    assert list(edited["jobs"]) == ["check", "links"]
    kept = edited["jobs"]["check"]["steps"]
    moved = edited["jobs"]["links"]["steps"]
    assert moved[0] == kept[0]
    assert moved[-1]["if"] == "always()"
    assert moved[-1]["with"]["if-no-files-found"] == "error"
    assert [s.get("run") for s in kept[1:]] == ["python build.py", "python validate.py"]
    assert moved[1]["run"] == "python links.py"
    # Only the trusted fixture is run, in sibling workspaces like the two runners.
    for name in ["links", "check"]:
        directory = tmp_path / name
        directory.mkdir()
        for step in edited["jobs"][name]["steps"]:
            if "run" in step:
                script = step["run"].split()[1]
                (directory / script).write_text((tmp_path / script).read_text())
                subprocess.run([sys.executable, script], cwd=directory, check=True)
    assert (tmp_path / "links/reports/links.json").is_file()
    assert "patch" not in propose(tmp_path, review, history)
    apply(tmp_path, offered["patch"], "-R")
    assert path.read_text() == WORKFLOW
    assert propose(tmp_path, review, history) == offered


def test_matrix_and_timing_markers_preserve_both_python_versions(tmp_path):
    source = (
        WORKFLOW.replace("name: Check docs", "name: Check ${{ matrix.python }}")
        .replace(
            "    steps:",
            '    strategy:\n      matrix:\n        python: ["3.11", "3.12"]\n    steps:',
        )
        .replace(
            "run: python build.py", "run: |\n          python build.py\n          python lint.py"
        )
        .replace(
            "run: python links.py", "if: matrix.python == '3.12'\n        run: python links.py"
        )
        .replace("if: always()", "if: always() && matrix.python == '3.12'")
    )
    path, review, history = checkout(tmp_path, source)
    review["timing_boundaries"] = {"python lint.py": "Lint"}
    row = history[0]
    row["last"] = ["Check 3.12"]
    row["jobs"][0]["name"] = "Check 3.12"
    row["jobs"][0]["finished"] = "2026-01-01T00:03:00Z"
    row["jobs"].append(
        {"name": "Check 3.11", "finished": "2026-01-01T00:01:00Z", "outcome": "success"}
    )
    offered = propose(tmp_path, review, history)
    for key in ("control_patch", "patch"):
        apply(tmp_path, offered[key])
        jobs = yaml.load(path.read_text(), Loader=yaml.BaseLoader)["jobs"]
        assert jobs["check"]["strategy"]["matrix"]["python"] == ["3.11", "3.12"]
        assert jobs["check"]["steps"][2] == {"name": "Lint", "run": "python lint.py\n"}
        owner = jobs["check" if key == "control_patch" else "links"]
        if key == "patch":
            assert owner["strategy"]["matrix"]["python"] == ["3.12"]
        assert any(s.get("run") == "python links.py" for s in owner["steps"])
        apply(tmp_path, offered[key], "-R")
        assert path.read_text() == source


@pytest.mark.parametrize(
    ("target", "replacement"),
    [
        ("contents: read", "contents: write"),
        ("    steps:", "    needs: build\n    steps:"),
        ("    steps:", "    environment: staging\n    steps:"),
        ("actions/checkout@v7", "actions/download-artifact@v6"),
        ("actions/checkout@v7", "vendor/opaque@v1"),
        ("python links.py", "$COMMAND"),
        ("python links.py", "${{ inputs.command }}"),
        ("python links.py", "python links.py\n        continue-on-error: true"),
        ("if: always()", "if: success()"),
        ("- name: Build", "- name: Validate links"),
        ("if-no-files-found: warn", "if-no-files-found: ignore"),
    ],
)
def test_unsupported_steps_and_dependencies_never_get_a_patch(tmp_path, target, replacement):
    path, review, history = checkout(tmp_path, WORKFLOW.replace(target, replacement))
    result = propose(tmp_path, review, history)
    assert result["status"] == "unknown" and "patch" not in result
    assert path.read_text() == WORKFLOW.replace(target, replacement)


def test_require_fresh_evidence_and_decline_a_useless_split(tmp_path):
    path, review, history = checkout(tmp_path)
    assert propose(tmp_path, review, [])["status"] == "unknown"
    assert propose(tmp_path, review | {"independence": ""}, history)["status"] == "unknown"
    history[0]["jobs"][0]["steps"][0]["seconds"] = 0
    assert propose(tmp_path, review, history)["status"] == "keep"
    path.write_text(WORKFLOW + "# later change\n")
    assert propose(tmp_path, review, history)["status"] == "unknown"
