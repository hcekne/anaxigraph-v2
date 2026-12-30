"""Replay same-second edits in a disposable project with actual pytest recordings."""

from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
import tempfile
from pathlib import Path
from time import perf_counter

from anaxigraph import recorder
from anaxigraph.application import Application

CHANGES = {
    "app/price.py": "VALUE = 7\n",
    "app/child.py": "VALUE = 7\n",
    "tests/test_assertion.py": "def test_price(): assert 7 == 7\n",
}
FILES = {
    "app/__init__.py": "",
    "tests/test_import.py": "from app.price import VALUE\ndef test_price(): assert VALUE == 7\n",
    "tests/test_child.py": (
        "import subprocess, sys\ndef test_price():\n"
        "    cmd = [sys.executable, '-c', 'from app.child import VALUE; print(VALUE)']\n"
        "    assert subprocess.check_output(cmd).strip() == b'7'\n"
    ),
    "tests/test_control.py": "def test_control(): assert 6 + 1 == 7\n",
}


def _pytest(root, env, *extra):
    command = [
        sys.executable,
        "-m",
        "pytest",
        "-q",
        "-p",
        "no:cacheprovider",
        "tests",
        *extra,
    ]
    start = perf_counter()
    run = subprocess.run(command, cwd=root, env=env, capture_output=True, text=True, timeout=60)
    if run.returncode not in (0, 1):
        raise RuntimeError(run.stdout + run.stderr)
    return run.returncode, round(perf_counter() - start, 3)


def _record(root, env, mode):
    folder = root.parent / mode
    folder.mkdir()
    app = Application(root)
    recording = app.start_recording("shop")
    settings = env | {
        "PYTHONPATH": str(Path(recorder.__file__).parent),
        "ANAXIGRAPH_ROOT": str(root),
        "ANAXIGRAPH_RECORDING": recording["manifest"],
        "ANAXIGRAPH_TRACE_CHILDREN": "1",
        "ANAXIGRAPH_READS": str(folder / "reads.json"),
        "COVERAGE_FILE": str(folder / ".coverage"),
    }
    if mode == "disable_writes":
        settings["PYTHONDONTWRITEBYTECODE"] = "1"
    elif mode == "isolated":
        settings["PYTHONPYCACHEPREFIX"] = str(folder / "bytecode")
    elif mode == "fresh_python_env":
        settings.update(recording["fresh_python_env"])
    code, elapsed = _pytest(
        root,
        settings,
        "-p",
        "pytest_cov.plugin",
        "-p",
        "anaxigraph_reads",
        "--cov=app",
        "--cov-context=test",
        "--cov-report=",
        f"--junitxml={folder / 'junit.xml'}",
    )
    summary = app.record_tests(
        folder / ".coverage",
        "shop",
        ["app", "tests"],
        junit=[folder / "junit.xml"],
        reads=folder / "reads.json",
    )
    saved = json.loads(Path(summary["path"]).read_bytes())
    failures = sorted(saved["failed_cases"])
    tests = {name for name in FILES | CHANGES if name.startswith("tests/")}
    if set(saved["tests"]) != tests or bool(code) != bool(failures):
        raise ValueError("Incomplete or inconsistent replay")
    return {
        "mode": mode,
        "pytest_seconds": elapsed,
        "status": saved["provenance"]["status"],
        "failed_tests": failures,
    }


def replay(*, compare=True):
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("ANAXIGRAPH_", "PYTHON", "PYTEST_", "COV_CORE_", "COVERAGE_"))
    }
    env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder).resolve() / "shop"
        stamp = 1_700_000_000
        for name, source in (FILES | CHANGES).items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(source)
            os.utime(path, (stamp, stamp))
        if _pytest(root, env)[0]:
            raise ValueError("The fixture must pass before the edits")
        for name, source in CHANGES.items():
            path = root / name
            path.write_text(source.replace("7", "9", 1))
            os.utime(path, (stamp, stamp))
        controls = ("warm", "disable_writes", "isolated") if compare else ()
        rows = [_record(root, env, mode) for mode in (*controls, "fresh_python_env")]
        if compare:
            for name in CHANGES:
                os.utime(root / name, (stamp + 2, stamp + 2))
            rows.append(_record(root, env, "later_timestamp"))
    return {"python": platform.python_version(), "runs": rows}


if __name__ == "__main__":
    print(json.dumps(replay(), indent=2))
