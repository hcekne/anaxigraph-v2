"""Exercise this repository's CI shell with two controlled suites, never a target checkout."""

import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

CI = Path(__file__).resolve().parents[2] / ".github/workflows/ci.yml"

# Each test command waits for the other to start. Serial execution cannot pass.
FAKE_UV = r"""
uv() {
  case "$*" in
    "run anaxigraph record-tests --start "*) phase=start ;;
    "run anaxigraph tests --recorder") phase=recorder; echo /recorder ;;
    "run anaxigraph record-tests --suite "*) phase=save ;;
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
    printf '%s progress' "$phase"
  fi
  touch "$phase"
  if [[ "$phase" == unit || "$phase" == experiments ]]; then
    for i in {1..200}; do
      if [[ -f unit && -f experiments || -f failed_before_tests ]]; then break; fi
      sleep 0.01
    done
    [[ -f unit && -f experiments || -f failed_before_tests ]] || return 76
    echo " complete"
  fi
  if [[ "$phase" == "$FAULT" ]]; then
    touch failed_before_tests
    return 9
  fi
  return 0
}
"""


@pytest.mark.skipif(shutil.which("bash") is None, reason="This CI job runs on Ubuntu")
@pytest.mark.parametrize("fault", ["", "start", "recorder", "unit", "save", "experiments"])
def test_both_suites_finish_and_only_successful_recording_enables_upload(tmp_path, fault):
    steps = yaml.load(CI.read_text(), Loader=yaml.BaseLoader)["jobs"]["v2"]["steps"]
    [script] = [step["run"] for step in steps if step.get("id") == "suites"]
    [upload] = [s for s in steps if s.get("name") == "Retain source-bound unit-test evidence"]
    assert "steps.suites.outputs.recorded == 'true'" in upload["if"]
    assert upload["with"]["if-no-files-found"] == "error"
    result = subprocess.run(
        ["bash", "-e", "-c", FAKE_UV + script],
        cwd=tmp_path,
        env={
            "RUNNER_TEMP": str(tmp_path),
            "GITHUB_WORKSPACE": str(tmp_path),
            "GITHUB_OUTPUT": str(tmp_path / "outputs"),
            "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"),
            "FAULT": fault,
        },
        text=True,
        capture_output=True,
        timeout=15,
    )
    assert result.returncode == int(bool(fault)), result.stdout + result.stderr
    summary = (tmp_path / "summary").read_text().splitlines()
    assert len(summary) == 2
    for name in ("unit", "experiments"):
        failed = fault and name == ("experiments" if fault == "experiments" else "unit")
        [line] = [row for row in summary if row.startswith(name + " ")]
        assert line.endswith("exit code " + ("9" if failed else "0"))
        assert (f"::error title={name} suite failed" in result.stdout) == bool(failed)
    lines = result.stdout.splitlines()
    assert "[experiments] experiments progress complete" in lines
    if fault not in {"start", "recorder"}:
        assert "[unit] unit progress complete" in lines
    assert (tmp_path / "experiments").exists()
    assert (tmp_path / "save").is_file() == (fault in {"", "save", "experiments"})
    if fault in {"", "experiments"}:
        assert (tmp_path / "outputs").read_text().strip() == "recorded=true"
    else:
        assert not (tmp_path / "outputs").exists()
