"""Check the recording instructions against compiled application, child and test code."""

import subprocess
from pathlib import Path

import pytest

from .recording_cache import replay


def test_fresh_settings_catch_all_three_edits_with_an_existing_cache():
    [run] = replay(compare=False)["runs"]
    assert run["status"] == "verified"
    assert run["failed_tests"] == [
        "tests/test_assertion.py",
        "tests/test_child.py",
        "tests/test_import.py",
    ]


@pytest.mark.parametrize(
    "pytest_exit, save_exit, expected, saved",
    [(0, 0, 0, True), (1, 0, 1, True), (2, 0, 2, False), (0, 1, 1, True)],
)
def test_guide_preserves_test_failures_and_stops_on_incomplete_runs(
    tmp_path, pytest_exit, save_exit, expected, saved
):
    guide = (Path(__file__).parents[2] / "docs/usage.md").read_text()
    example = guide.split("## Tests for a change\n", 1)[1].split("```bash\n", 1)[1].split("```")[0]
    (tmp_path / "backend").mkdir()
    commands = """
anaxigraph() {
  if [[ "$2" == --coverage ]]; then touch save_attempted; return "$save_exit"; fi
}
python() { return "$pytest_exit"; }
"""
    result = subprocess.run(
        ["bash", "-ec", f"pytest_exit={pytest_exit}\nsave_exit={save_exit}\n" + commands + example],
        cwd=tmp_path,
    )
    assert result.returncode == expected
    assert (tmp_path / "save_attempted").exists() == saved
