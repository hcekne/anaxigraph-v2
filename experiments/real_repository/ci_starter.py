"""Propose a first GitHub Actions check for one locked Python CLI package."""

from __future__ import annotations

import argparse
import json
import re
import tomllib
from difflib import unified_diff
from pathlib import Path, PurePosixPath

from anaxigraph.indexing.ci_evidence import capture_ci_evidence
from anaxigraph.indexing.discovery import capture_sources, discover
from anaxigraph.indexing.package_metadata import MAX_MANIFEST_BYTES

DESTINATION = ".github/workflows/verify.yml"


def _workflow(python, script, dev, lint, paths):
    fast = (
        """
      - name: Check Python code
        run: .venv/bin/ruff check ."""
        if lint
        else ""
    )
    return f"""name: Verify Python package
'on': [push, pull_request]
permissions:
  contents: read
jobs:
  verify:
    runs-on: ubuntu-latest
    env:
      UV_PYTHON: "{python}"
      UV_PYTHON_DOWNLOADS: never
    steps:
      - uses: actions/checkout@v7
        with:
          persist-credentials: false
      - uses: actions/setup-python@v7
        with:
          python-version: "{python}"
      - name: Install locked dependencies
        run: |
          python -m pip install uv==0.13.5
          uv sync --locked {dev}{fast}
      - name: Run all configured tests
        run: |
          .venv/bin/python -m pytest -o junit_family=xunit1 --junitxml="$RUNNER_TEMP/tests.xml"
          python -I - "$RUNNER_TEMP/tests.xml" <<'PY'
          import sys, tomllib
          from pathlib import Path
          from xml.etree import ElementTree
          expected = {paths!r}
          tool = tomllib.loads(Path("pyproject.toml").read_text("utf-8")).get("tool", {{}})
          declared = tool.get("pytest", {{}}).get("ini_options", {{}}).get("testpaths")
          if declared != expected:
              sys.exit("Declared testpaths changed. Review the required checks.")
          tests = ElementTree.parse(sys.argv[1]).findall(".//testcase")
          if any(case.find(tag) is not None for case in tests for tag in ("error", "failure")):
              sys.exit("The report contains failing tests")
          passed = [Path(t.get("file")) for t in tests if t.get("file") and t.find("skipped") is None]
          for root in expected:
              if not any(p.is_relative_to(root) and ".." not in p.parts and p.is_file() for p in passed):
                  sys.exit("No passing test recorded for " + root)
          PY
      - name: Build one wheel
        run: |
          mkdir "$RUNNER_TEMP/wheels"
          uv build --wheel --out-dir "$RUNNER_TEMP/wheels"
      - name: Exercise the installed wheel outside the checkout
        shell: bash
        run: |
          set -euo pipefail
          wheels=("$RUNNER_TEMP"/wheels/*.whl)
          test "${{#wheels[@]}}" -eq 1
          digest=$(sha256sum "${{wheels[0]}}")
          echo "$digest"
          envdir="$RUNNER_TEMP/installed"
          UV_PROJECT_ENVIRONMENT="$envdir" uv sync --locked --no-default-groups --no-install-project
          uv pip install --python "$envdir/bin/python" --no-deps "${{wheels[0]}}"
          uv pip check --python "$envdir/bin/python"
          unset PYTHONPATH
          cd "$RUNNER_TEMP"
          "$envdir/bin/python" -I - "$GITHUB_WORKSPACE/pyproject.toml" <<'PY'
          import subprocess, sys, tomllib
          from importlib.metadata import distribution
          from pathlib import Path
          project = tomllib.loads(Path(sys.argv[1]).read_text("utf-8"))["project"]
          expected = project["version"]
          installed = distribution(project["name"])
          if installed.version != expected:
              sys.exit("Installed version differs from the project")
          if not installed.entry_points.select(group="console_scripts", name="{script}"):
              sys.exit("The installed package does not supply this command")
          cli = Path(sys.executable).with_name("{script}")
          actual = subprocess.check_output([cli, "--version"], text=True).strip()
          if actual.split()[-1:] != [expected]:
              sys.exit("Installed command reported the wrong version")
          PY
          test "$(sha256sum "$RUNNER_TEMP"/wheels/*.whl)" = "$digest"
      - name: Retain the tested wheel
        uses: actions/upload-artifact@v6
        with:
          name: tested-wheel
          path: ${{{{ runner.temp }}}}/wheels/*.whl
          if-no-files-found: error
"""


def _deps(items):
    if not isinstance(items, list):
        raise ValueError("Expected an explicit list of development dependencies")
    return {
        match[1].lower()
        for item in items
        if isinstance(item, str) and (match := re.match(r"^\s*([\w.-]+)", item))
    }


def _plan(root, files, python, script):
    if "pyproject.toml" not in files or "uv.lock" not in files:
        raise ValueError("Need pyproject.toml and uv.lock at the project root")
    raw = capture_sources(root, ["pyproject.toml"], files, maximum=MAX_MANIFEST_BYTES)
    data = tomllib.loads(raw["pyproject.toml"])
    project = data.get("project", {})
    tool = data.get("tool", {})
    if "workspace" in tool.get("uv", {}) or any(
        p != "pyproject.toml" and PurePosixPath(p).name in {"pyproject.toml", "package.json"}
        for p in files
    ):
        raise ValueError("Review the other components and their required checks first")
    if not all(
        isinstance(item, str) and item
        for item in (
            project.get("name"),
            project.get("version"),
            data.get("build-system", {}).get("build-backend"),
        )
    ):
        raise ValueError("Need a named package, static version and declared build backend")
    if not re.fullmatch(r"3\.(?:1[1-9]|[2-9][0-9])", python or ""):
        raise ValueError("Choose one Python minor version from 3.11 onwards")
    entry = project.get("scripts", {}).get(script)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", script or "") or not (
        isinstance(entry, str) and re.fullmatch(r"[\w.]+:[\w.]+", entry)
    ):
        raise ValueError(
            "Select a declared console command that reports its version with --version"
        )
    paths = tool.get("pytest", {}).get("ini_options", {}).get("testpaths")
    if (
        not isinstance(paths, list)
        or not paths
        or not all(
            isinstance(p, str)
            and p.strip()
            and re.fullmatch(r"[a-zA-Z0-9_./ -]+", p)
            and any(PurePosixPath(f).is_relative_to(p) for f in files if f.endswith(".py"))
            for p in paths
        )
    ):
        raise ValueError("Declare simple relative pytest testpaths containing Python tests")
    roots = [PurePosixPath(p) for p in paths]
    if any(sum(root.is_relative_to(other) for other in roots) > 1 for root in roots):
        raise ValueError("Use separate pytest testpaths so each suite can be verified")
    groups = _deps(data.get("dependency-groups", {}).get("dev", []))
    extra = _deps(project.get("optional-dependencies", {}).get("dev", []))
    if "pytest" not in groups | extra:
        raise ValueError("Declare pytest in the dev group or dev extra")
    dev = " ".join(flag for flag, deps in (("--group dev", groups), ("--extra dev", extra)) if deps)
    return _workflow(python, script, dev, "ruff" in groups | extra, paths)


def propose(root: Path, python: str | None, script: str | None) -> dict:
    """Inspect inputs without invoking uv, importing the package or writing to the project."""
    try:
        directory = root / ".github/workflows"
        for path in (directory.parent, directory):
            if path.is_symlink() or (path.exists() and not path.is_dir()):
                raise ValueError("The workflow directory must be a regular project directory")
        snapshot, _, _ = discover(root, ())
        ci = capture_ci_evidence(root, snapshot.files)
        if ci["pipelines_total"] or any(
            p.suffix.lower() in (".yml", ".yaml") for p in directory.glob("*")
        ):
            return {"status": "existing", "reason": "Review existing CI before adding checks"}
        workflow = _plan(root, snapshot.files, python, script)
    except (ValueError, OSError) as error:
        return {"status": "needs_input", "reason": str(error)}
    except (AttributeError, TypeError):
        return {"status": "needs_input", "reason": "Check the project metadata structure"}
    return {
        "status": "proposed",
        "workflow": DESTINATION,
        "revision": snapshot.revision,
        "inputs": {key: snapshot.files[key] for key in ("pyproject.toml", "uv.lock")},
        "review": "Confirm the Python version, required checks and installed --version command before applying. No deployment configured.",
        "patch": "".join(
            unified_diff([], workflow.splitlines(True), "/dev/null", "b/" + DESTINATION)
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("--python")
    parser.add_argument("--version-command")
    parser.add_argument("--patch", action="store_true")
    args = parser.parse_args()
    result = propose(args.checkout.resolve(), args.python, args.version_command)
    if args.patch and "patch" not in result:
        parser.error(result["reason"])
    if args.patch:
        print(result["patch"], end="")
    else:
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
