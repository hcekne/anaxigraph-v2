"""Tie static suggestions to workflow inputs, never to arbitrary lines in the log."""

import json
import subprocess

import pytest

from . import failed_checks
from .conftest import git

WORKFLOW = ".github/workflows/checks.yml"
COMMAND = "uv run ruff check src tests"
REPO = "acme/shop"
JOB = REPO + "/actions/jobs/10"
ATTEMPT = REPO + "/actions/runs/7/attempts/2"
STAMP = "2026-12-29T10:00:01Z"


def _checkout(root, source):
    path = root / WORKFLOW
    path.parent.mkdir(parents=True)
    path.write_text(source)
    for file in ["src/package.py", "tests/test_amount.py", "scripts/quality.py", "ui.test.js"]:
        (root / file).parent.mkdir(exist_ok=True)
        (root / file).write_text("raise RuntimeError('must not run')\n")

    git(root, "init", "-q")
    git(root, "add", ".")
    git(root, "commit", "-qm", "workflow")
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()


def _log(*lines):
    return b"\xef\xbb\xbf" + "".join(f"{STAMP} {line}\r\n" for line in lines).encode()


def _step(name, number, outcome):
    return dict(
        name=name,
        number=number,
        status="completed",
        conclusion=outcome,
        started_at=STAMP,
        completed_at=STAMP,
    )


def _setup(root, monkeypatch, declaration=COMMAND, logged=COMMAND, extra="", duplicate=False):
    job = f"""    steps:
      - uses: actions/checkout@v7
      - name: Validate
        run: {declaration}
{extra}"""
    source = "jobs:\n  check:\n" + job + ("  another:\n" + job if duplicate else "")
    head = _checkout(root, source)
    run = dict(id=7, head_sha=head, run_attempt=2, path=WORKFLOW, repository={"full_name": REPO})
    meta = dict(
        id=10,
        run_id=7,
        run_attempt=2,
        head_sha=head,
        status="in_progress",
        conclusion=None,
        started_at=STAMP,
        completed_at=None,
        steps=[_step("Run actions/checkout@v7", 2, "success"), _step("Validate", 3, "failure")],
    )
    responses = {
        JOB: json.dumps(meta).encode(),
        ATTEMPT: json.dumps(run).encode(),
        JOB + "/steps/2/logs": _log("[command]/usr/bin/git log -1 --format=%H", head),
        JOB + "/steps/3/logs": _log(
            "##[group]Run " + logged,
            "\x1b[36;1m" + logged + "\x1b[0m",
            "shell: /usr/bin/bash -e {0}",
            "private output",
        ),
    }
    monkeypatch.setattr(failed_checks, "api_bytes", responses.__getitem__)
    return responses


def _check(root):
    result = failed_checks.github(root, REPO, "10", include_steps=True)
    assert result["static_checks"]["workflow"] == WORKFLOW
    assert "private" not in json.dumps(result)
    assert result["cases_pytest"] is None
    [step] = result["static_checks"]["steps"]
    return step


@pytest.mark.parametrize(
    "command",
    [
        COMMAND,
        "ruff format --check .",
        ".venv/bin/ruff check .",
        "uv run mypy",
        "python scripts/quality.py",
        "node --check ui.test.js",
        "node --test ui.test.js",
    ],
)
def test_declaration_position_and_header_agree_on_a_literal_check(tmp_path, monkeypatch, command):
    data = _setup(tmp_path, monkeypatch, command, command)
    assert _check(tmp_path) == {"number": 3, "line": 5, "argv": command.split()}
    meta = json.loads(data[JOB]) | dict(
        status="completed", conclusion="failure", completed_at=STAMP
    )
    data[JOB] = json.dumps(meta).encode()
    assert _check(tmp_path)["argv"] == command.split()


@pytest.mark.parametrize("logged", ["scripts/check", "mypy"])
def test_delegated_script_needs_a_matching_header_even_for_inspection(
    tmp_path, monkeypatch, logged
):
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts/check").write_text("exit 1\n")
    _setup(tmp_path, monkeypatch, "scripts/check", logged)
    step = _check(tmp_path)
    assert step["argv"] is None
    assert step.get("inspect") == ("scripts/check" if logged == "scripts/check" else None)


@pytest.mark.parametrize(
    "command",
    [
        "uv run ruff check src --fix",
        "uv run ruff check absent",
        "uv run ruff check ../other",
        "uv run ruff check src && publish",
        "uv run ruff check $TARGET",
        "uv run ruff check src; echo private",
        "FOO=private mypy",
        "node --test https://example.org/private",
        "python scripts/deploy.py",
    ],
)
def test_even_a_matching_log_cannot_turn_unsupported_text_into_arguments(
    tmp_path, monkeypatch, command
):
    _setup(tmp_path, monkeypatch, command, command)
    step = _check(tmp_path)
    assert step["argv"] is None and step["reason"]


@pytest.mark.parametrize(
    "problem", ["echo", "other", "directory", "multi", "shell", "duplicate", "clock", "shifted"]
)
def test_do_not_guess_which_step_to_repeat(tmp_path, monkeypatch, problem):
    data = _setup(
        tmp_path,
        monkeypatch,
        logged="mypy" if problem == "other" else COMMAND,
        extra="        working-directory: src\n" if problem == "directory" else "",
        duplicate=problem == "duplicate",
    )
    log = JOB + "/steps/3/logs"
    if problem == "echo":
        data[log] = data[log].replace(b"##[group]Run ", b"project output ")
    elif problem == "multi":
        data[log] = data[log].replace(b"shell:", b"private\nshell:")
    elif problem == "shell":
        data[log] = data[log].replace(b"/usr/bin/bash", b"other")
    elif problem == "clock":
        data[log] = data[log].replace(b"10:00", b"10:30")
    elif problem == "shifted":
        job = json.loads(data[JOB])
        job["steps"][1]["number"] = 4
        data[JOB] = json.dumps(job).encode()
        data[JOB + "/steps/4/logs"] = data.pop(log)
    step = _check(tmp_path)
    assert step["argv"] is None and step["reason"]


@pytest.mark.parametrize(
    "field,value",
    [
        ("id", 8),
        ("head_sha", "1" * 40),
        ("run_attempt", 1),
        ("repository", {"full_name": "different/repo"}),
        ("path", "../other.yml"),
    ],
)
def test_workflow_identity_must_agree_with_the_job(tmp_path, monkeypatch, field, value):
    data = _setup(tmp_path, monkeypatch)
    data[ATTEMPT] = json.dumps(json.loads(data[ATTEMPT]) | {field: value}).encode()
    with pytest.raises(ValueError):
        _check(tmp_path)
