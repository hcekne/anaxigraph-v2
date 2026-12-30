"""Exercise this repository's CI shell with controlled suites and a simulated drift run."""

import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from anaxigraph.indexing.ci_evidence import capture_ci_evidence

CI = Path(__file__).resolve().parents[2] / ".github/workflows/ci.yml"
RUNNER = CI.parents[2] / "scripts/ci/run_suites.sh"

# Each test command waits for the other to start. Serial execution cannot pass.
FAKE_UV = r"""
uv() {
  case "$*" in
    "run anaxigraph record-tests --start "*) phase=start ;;
    "run anaxigraph tests --recorder") phase=recorder; echo /recorder ;;
    "run anaxigraph record-tests --suite "*) phase=save ;;
    "run python -m experiments.drift.campaign qualify --state $RUNNER_TEMP/drift-qualification")
      phase=drift
      [[ -z "$ANAXIGRAPH_RECORDING$ANAXIGRAPH_READS$ANAXIGRAPH_TRACE_CHILDREN" ]] || return 77
      [[ -f experiments_finished ]] || return 78
      echo "qualify"
      ;;
    "run pytest experiments "*)
      phase=experiments
      [[ -z "$ANAXIGRAPH_RECORDING$ANAXIGRAPH_READS$ANAXIGRAPH_TRACE_CHILDREN" ]] || return 70
      [[ "$*" == *"/experiments-cache"* ]] || return 71
      ;;
    "run pytest "*)
      phase=unit
      [[ -n "$ANAXIGRAPH_RECORDING" && -n "$ANAXIGRAPH_READS" ]] || return 72
      [[ "$PYTHONPATH" == /recorder && "$ANAXIGRAPH_TRACE_CHILDREN" == 1 ]] || return 73
      [[ "$*" == *"/unit-cache"* ]] || return 74
      ;;
    *) return 75 ;;
  esac
  if [[ "$phase" == unit || "$phase" == experiments ]]; then
    [[ "$*" == *"-o pythonpath=scripts/ci -p early_failure"* ]] || return 79
    printf '%s progress' "$phase"
  fi
  touch "$phase"
  if [[ "$phase" == unit || "$phase" == experiments ]]; then
    for i in {1..200}; do
      if [[ -f unit && -f experiments || -f failed_before_tests ]]; then break; fi
      sleep 0.01
    done
    [[ -f unit && -f experiments || -f failed_before_tests ]] || return 76
    if [[ "$CHECK_PACKAGE" == true ]]; then
      for i in {1..200}; do
        if [[ -f package ]]; then break; fi
        sleep 0.01
      done
      [[ -f package ]] || return 80
    fi
    if [[ "$phase" == unit && "$QUALIFY_DRIFT" == true && "$FAULT" != experiments ]]; then
      for i in {1..200}; do
        if [[ -f drift ]]; then break; fi
        sleep 0.01
      done
      [[ -f drift ]] || return 79
    fi
    echo " complete"
  fi
  if [[ "$phase" == "$FAULT" ]]; then
    touch failed_before_tests
    return 9
  fi
  if [[ "$phase" == experiments ]]; then touch experiments_finished; fi
  return 0
}
"""


PACKAGE = r"""
[[ "$1" == package ]] || exit 83
[[ -z "$ANAXIGRAPH_RECORDING$ANAXIGRAPH_READS$ANAXIGRAPH_TRACE_CHILDREN" ]] || exit 81
touch package
for i in {1..200}; do
  if [[ -f experiments ]]; then break; fi
  sleep 0.01
done
[[ -f experiments ]] || exit 82
echo "checking installed wheel"
if [[ "$FAULT" == package ]]; then exit 9; fi
"""


@pytest.mark.skipif(shutil.which("bash") is None, reason="This CI job runs on Ubuntu")
@pytest.mark.parametrize(
    ("qualify", "package", "fault"),
    [
        (enabled, True, fault)
        for enabled in (False, True)
        for fault in ("", "start", "recorder", "unit", "save", "experiments", "package")
    ]
    + [(True, True, "drift"), (False, False, ""), (False, False, "unit")],
)
def test_suites_finish_and_only_successful_recording_enables_its_upload(
    tmp_path, qualify, package, fault
):
    steps = yaml.load(CI.read_text(), Loader=yaml.BaseLoader)["jobs"]["v2"]["steps"]
    [suites] = [step for step in steps if step.get("id") == "suites"]
    condition = suites["env"]["QUALIFY_DRIFT"]
    assert suites["env"]["CHECK_PACKAGE"] == "${{ job.status == 'success' }}"
    assert suites["run"] == "bash scripts/ci/run_suites.sh"
    # The driver invokes itself as a separate process. Supply a controlled
    # package check as $0 while exercising its actual launch, pipe and wait.
    script = tmp_path / "runner.sh"
    script.write_text(PACKAGE)
    assert "matrix.python == '3.12' && job.status == 'success'" in condition
    [evidence] = [s for s in steps if s.get("name") == "Retain drift qualification evidence"]
    assert "always() && steps.suites.outputs.drift_started == 'true'" in evidence["if"]
    assert evidence["with"]["if-no-files-found"] == "error"
    [upload] = [s for s in steps if s.get("name") == "Retain source-bound unit-test evidence"]
    assert "steps.suites.outputs.recorded == 'true'" in upload["if"]
    assert upload["with"]["if-no-files-found"] == "error"
    result = subprocess.run(
        ["bash", "-c", FAKE_UV + RUNNER.read_text(), str(script)],
        cwd=tmp_path,
        env={
            "RUNNER_TEMP": str(tmp_path),
            "GITHUB_WORKSPACE": str(tmp_path),
            "GITHUB_OUTPUT": str(tmp_path / "outputs"),
            "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"),
            "FAULT": fault,
            "QUALIFY_DRIFT": str(qualify).lower(),
            "CHECK_PACKAGE": str(package).lower(),
        },
        text=True,
        capture_output=True,
        timeout=15,
    )
    assert result.returncode == int(bool(fault)), result.stdout + result.stderr
    summary = (tmp_path / "summary").read_text().splitlines()
    drift = qualify and fault != "experiments"
    assert (tmp_path / "drift").exists() == drift
    assert ("[drift] qualify" in result.stdout.splitlines()) == drift
    assert ("[package] checking installed wheel" in result.stdout.splitlines()) == package
    assert (tmp_path / "package").exists() == package
    expected = (
        ["unit", "experiments"] + (["drift"] if drift else []) + (["package"] if package else [])
    )
    assert len(summary) == len(expected)
    for name in expected:
        failed = name == ("unit" if fault in {"start", "recorder", "save"} else fault)
        [line] = [row for row in summary if row.startswith(name + " ")]
        assert line.endswith("exit code " + ("9" if failed else "0"))
        assert (f"::error title={name} suite failed" in result.stdout) == bool(failed)
    lines = result.stdout.splitlines()
    assert "[experiments] experiments progress complete" in lines
    if fault not in {"start", "recorder"}:
        assert "[unit] unit progress complete" in lines
    assert (tmp_path / "experiments").exists()
    recorded = fault in {"", "experiments", "drift", "package"}
    assert (tmp_path / "save").is_file() == (recorded or fault == "save")
    outputs = tmp_path / "outputs"
    flags = outputs.read_text().splitlines() if outputs.exists() else []
    assert flags == (["drift_started=true"] if drift else []) + (
        ["recorded=true"] if recorded else []
    )


def test_every_static_check_has_an_independent_result_and_a_complete_command():
    steps = yaml.load(CI.read_text(), Loader=yaml.BaseLoader)["jobs"]["v2"]["steps"]
    start = next(i for i, step in enumerate(steps) if step.get("id") == "install") + 1
    end = next(i for i, step in enumerate(steps) if step.get("id") == "suites")
    checks = steps[start:end]
    commands = [
        "uv run ruff check src tests scripts experiments",
        "uv run ruff format --check src tests scripts experiments",
        "uv run mypy",
        "uv run python scripts/quality.py",
        "node --check src/anaxigraph/interfaces/assets/app.js",
        "node --check src/anaxigraph/interfaces/assets/ci.js",
        "node --check src/anaxigraph/interfaces/assets/workspace.js",
        "node --check experiments/dashboard_evals/assets/evals.js",
        "node --test experiments/dashboard_evals/validation.test.cjs",
    ]
    assert [step["run"] for step in checks] == commands
    assert len({step["name"] for step in checks}) == len(commands)
    for step in steps[start : end + 1]:
        assert step["if"] == "${{ !cancelled() && steps.install.outcome == 'success' }}"
        assert "continue-on-error" not in step
    root = CI.parents[2]
    files = {CI.relative_to(root).as_posix(): hashlib.sha256(CI.read_bytes()).hexdigest()}
    [pipeline] = capture_ci_evidence(root, files)["pipelines"]
    [job] = pipeline["jobs"]
    assert not job["steps_truncated"]
    assert [entry["run"] for entry in job["steps"][start:end]] == commands


def test_the_ci_review_sees_the_runner_and_its_package_checks():
    root = CI.parents[2]
    paths = [CI, RUNNER, root / "scripts/release_artifacts.py"]
    files = {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths
    }
    review = capture_ci_evidence(root, files)
    scripts = {row["path"]: row for row in review["script_references"]["files"]}
    runner = scripts["scripts/ci/run_suites.sh"]
    assert "uv build" in runner["source"] and "uvx --from" in runner["source"]
    assert "record-tests --start" in runner["source"]
    assert "wait " in runner["source"] and "package_pid" in runner["source"]
    assert scripts["scripts/release_artifacts.py"]["status"] == "captured"


def test_failing_cases_are_named_before_the_suite_ends_without_printing_parameters(tmp_path):
    (tmp_path / "test_sample.py").write_text(
        """from pathlib import Path
import pytest

@pytest.fixture
def broken_start():
    pytest.fail("setup detail")

@pytest.fixture
def broken_end():
    yield
    pytest.fail("teardown detail")

def test_setup(broken_start): pass

@pytest.mark.parametrize("value", [1], ids=["parameter-detail"])
def test_amount(value):
    print("captured detail")
    assert value == 2

def test_cleanup(broken_end): pass

@pytest.mark.xfail
def test_known(): assert False

def test_still_running():
    Path("early.log").write_bytes(Path("full.log").read_bytes())
"""
    )
    run, full = _run_with_notices(tmp_path)
    early = (tmp_path / "early.log").read_text()
    assert run.returncode == 1 and "1 failed, 2 passed, 1 xfailed, 2 errors" in full
    assert early.count("Test failed during") == 3
    for phase, name in [("setup", "setup"), ("call", "amount"), ("teardown", "cleanup")]:
        assert f"Test failed during {phase} at test_sample.py::test_{name}" in early
    for value in ["setup detail", "captured detail", "parameter-detail", "teardown detail"]:
        assert value not in early and value in full


def test_collection_errors_keep_their_final_details_and_omit_unusual_names(tmp_path):
    for name in ("test_load.py", "test_odd name.py"):
        (tmp_path / name).write_text("raise ValueError('collection detail')\n")
    run, full = _run_with_notices(tmp_path)
    early, _, detail = full.partition("ERROR collecting")
    assert run.returncode == 2 and "ValueError: collection detail" in detail
    assert "Test failed during collect at test_load.py" in early
    assert "Test failed during collect (see final report)" in early
    assert "test_odd name" not in early and "test_odd name" in detail


def _run_with_notices(tmp_path):
    plugins = CI.parents[2] / "scripts" / "ci"
    with (tmp_path / "full.log").open("wb") as log:
        run = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                "-o",
                f"pythonpath={plugins}",
                "-p",
                "early_failure",
            ],
            cwd=tmp_path,
            env={**os.environ, "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"},
            stdout=log,
            stderr=subprocess.STDOUT,
            timeout=30,
        )
    return run, (tmp_path / "full.log").read_text()
