"""Propose a first GitHub Actions check for a locked Python CLI and an optional consumer."""

from __future__ import annotations

import argparse
import json
import re
import tomllib
from dataclasses import dataclass
from difflib import unified_diff
from pathlib import Path, PurePosixPath

from anaxigraph.indexing.ci_evidence import capture_ci_evidence
from anaxigraph.indexing.discovery import capture_sources, discover
from anaxigraph.indexing.package_metadata import MAX_MANIFEST_BYTES

DESTINATION = ".github/workflows/verify.yml"
_WHEEL_CHECK = """test "$(sha256sum "$RUNNER_TEMP"/wheels/*.whl)" = "$digest" || {
            echo "The tested wheel changed. Check the build and tests before retaining it." >&2
            exit 1
          }"""


@dataclass(frozen=True)
class _Package:
    folder: str
    name: str
    project: dict
    paths: list[str]
    dev: str
    lint: bool


def _tests(paths, *, installed=False):
    command = ".venv/bin/python -m pytest"
    report = "tests"
    if installed:
        # A configured pythonpath can put an unpackaged source tree ahead of the wheel.
        command = ".venv/bin/python -I -m pytest --import-mode=importlib -o pythonpath="
        report = "consumer"
    return f"""          {command} -o junit_family=xunit1 --junitxml="$RUNNER_TEMP/{report}.xml"
          python -I - "$RUNNER_TEMP/{report}.xml" <<'PY'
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
          PY"""


def _consumer_step(provider, consumer):
    if consumer is None:
        return ""
    lint = "\n          .venv/bin/ruff check ." if consumer.lint else ""
    return f"""
      - name: Test the installed wheel with {consumer.name}
        shell: bash
        run: |
          set -euo pipefail
          cd "{consumer.folder}"
          digest=$(cat "$RUNNER_TEMP/wheel.sha256")
          uv sync --locked --no-editable --no-install-package {provider.name} {consumer.dev}{lint}
          {_WHEEL_CHECK}
          uv pip install --python .venv/bin/python --no-deps --reinstall "$RUNNER_TEMP"/wheels/*.whl
          uv pip check --python .venv/bin/python
          .venv/bin/python -I - <<'PY'
          from importlib.metadata import requires
          from packaging.requirements import Requirement
          from packaging.utils import canonicalize_name
          dependencies = [Requirement(r) for r in requires("{consumer.name}") or []]
          if not any(canonicalize_name(d.name) == "{provider.name}" and not d.marker for d in dependencies):
              raise SystemExit("Installed consumer lost its required dependency on {provider.name}")
          PY
{_tests(consumer.paths, installed=True)}
          {_WHEEL_CHECK}"""


def _workflow(python, script, package, consumer, manifests):
    fast = (
        """
      - name: Check Python code
        run: .venv/bin/ruff check ."""
        if package.lint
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
          python -I - <<'PY'
          import subprocess, tomllib
          from pathlib import Path
          expected = {manifests!r}
          files = subprocess.check_output(["git", "ls-files", "-z"]).split(b"\\0")
          manifests = [p.decode() for p in files if p.split(b"/")[-1] in (b"pyproject.toml", b"package.json")]
          if sorted(manifests) != sorted(expected):
              raise SystemExit("Package declarations changed. Review required consumers.")
          for path, name in expected.items():
              project = tomllib.loads(Path(path).read_text("utf-8")).get("project", {{}})
              if project.get("name") != name:
                  raise SystemExit(f"Expected {{name}} in {{path}}. Review required consumers.")
          PY
          python -m pip install uv==0.13.5
          uv sync --locked {package.dev}{fast}
      - name: Run all configured tests
        run: |
{_tests(package.paths)}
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
          echo "$digest" | tee "$RUNNER_TEMP/wheel.sha256"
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
          {_WHEEL_CHECK}{_consumer_step(package, consumer)}
      - name: Retain the tested wheel
        uses: actions/upload-artifact@v6
        with:
          name: tested-wheel
          path: ${{{{ runner.temp }}}}/wheels/*.whl
          if-no-files-found: error
"""


def _name(value):
    return re.sub(r"[-_.]+", "-", value).lower()


def _deps(items, *, unconditional=False):
    if not isinstance(items, list):
        raise ValueError("Expected a list of package dependencies")
    return {
        _name(match[1])
        for item in items
        if isinstance(item, str)
        and (not unconditional or ";" not in item)
        and (match := re.match(r"^\s*([\w.-]+)", item))
    }


def _package(root, files, folder):
    if "pyproject.toml" not in files or "uv.lock" not in files:
        raise ValueError(f"Need pyproject.toml and uv.lock in {folder or 'the project root'}")
    raw = capture_sources(root, ["pyproject.toml"], files, maximum=MAX_MANIFEST_BYTES)
    data = tomllib.loads(raw["pyproject.toml"])
    project = data.get("project", {})
    tool = data.get("tool", {})
    if "workspace" in tool.get("uv", {}):
        raise ValueError("Review workspace packages and their required checks first")
    if not all(
        isinstance(item, str) and item
        for item in (
            project.get("name"),
            project.get("version"),
            data.get("build-system", {}).get("build-backend"),
        )
    ):
        raise ValueError("Need a named package, static version and declared build backend")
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
    name = project["name"]
    if not re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9._-]*[a-zA-Z0-9])?", name):
        raise ValueError("Expected a simple distribution name")
    return _Package(folder, _name(name), project, paths, dev, "ruff" in groups | extra)


def _plan(root, files, python, script, folder):
    if folder is not None and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", folder):
        raise ValueError("Choose a consumer folder directly below the project root")
    manifests = {"pyproject.toml"}
    if folder:
        manifests.add(folder + "/pyproject.toml")
    found = {p for p in files if PurePosixPath(p).name in {"pyproject.toml", "package.json"}}
    if found != manifests:
        raise ValueError("Review all package declarations and their required checks first")
    package = _package(root, files, "")
    if not re.fullmatch(r"3\.(?:1[1-9]|[2-9][0-9])", python or ""):
        raise ValueError("Choose one Python minor version from 3.11 onwards")
    entry = package.project.get("scripts", {}).get(script)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", script or "") or not (
        isinstance(entry, str) and re.fullmatch(r"[\w.]+:[\w.]+", entry)
    ):
        raise ValueError(
            "Select a declared console command that reports its version with --version"
        )
    consumer = None
    if folder:
        nested = {
            k.removeprefix(folder + "/"): v for k, v in files.items() if k.startswith(folder + "/")
        }
        consumer = _package(root / folder, nested, folder)
        dependencies = _deps(consumer.project.get("dependencies", []), unconditional=True)
        if consumer.name == package.name or package.name not in dependencies:
            raise ValueError("A separate consumer must always depend directly on the CLI package")
        if any(
            PurePosixPath(p).is_relative_to(folder) or PurePosixPath(folder).is_relative_to(p)
            for p in package.paths
        ):
            raise ValueError("Keep provider and consumer testpaths separate")
    names = {"pyproject.toml": package.project["name"]}
    if consumer:
        names[consumer.folder + "/pyproject.toml"] = consumer.project["name"]
    return _workflow(python, script, package, consumer, names), manifests


def propose(
    root: Path, python: str | None, script: str | None, *, consumer: str | None = None
) -> dict:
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
        workflow, manifests = _plan(root, snapshot.files, python, script, consumer)
    except (ValueError, OSError) as error:
        return {"status": "needs_input", "reason": str(error)}
    except (AttributeError, TypeError):
        return {"status": "needs_input", "reason": "Check the project metadata structure"}
    return {
        "status": "proposed",
        "workflow": DESTINATION,
        "revision": snapshot.revision,
        "inputs": {
            key: snapshot.files[key]
            for path in sorted(manifests)
            for key in (path, str(PurePosixPath(path).with_name("uv.lock")))
        },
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
    parser.add_argument("--consumer", help="Folder of a separately locked Python consumer")
    parser.add_argument("--patch", action="store_true")
    args = parser.parse_args()
    result = propose(
        args.checkout.resolve(), args.python, args.version_command, consumer=args.consumer
    )
    if args.patch and "patch" not in result:
        parser.error(result["reason"])
    if args.patch:
        print(result["patch"], end="")
    else:
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
