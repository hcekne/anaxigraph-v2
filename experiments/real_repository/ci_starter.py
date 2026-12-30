"""Propose a first GitHub Actions check for a locked Python CLI and an optional consumer."""

from __future__ import annotations

import argparse
import json
import re
import shlex
import tomllib
from dataclasses import dataclass
from difflib import unified_diff
from pathlib import Path, PurePosixPath

from anaxigraph.indexing.ci_evidence import capture_ci_evidence
from anaxigraph.indexing.discovery import _git, capture_sources, discover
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
    test_files: frozenset[str]


def _requirements(nodes, provider, consumer, previous):
    """Map reviewed checkout-relative node IDs to each invocation's local JUnit identity."""
    packages = {"tests": provider, "consumer": consumer, "previous-consumer": previous}
    groups = {report: {} for report in packages}
    if not nodes:
        return groups
    locations = {}
    for report, package in packages.items():
        if package:
            prefix = ".previous/" if report == "previous-consumer" else ""
            for path in package.test_files:
                locations[prefix + str(PurePosixPath(package.folder) / path)] = (report, path)
    for node in nodes:
        if not isinstance(node, str) or not re.fullmatch(
            r"[\w./ -]+\.py(?:::[A-Za-z_]\w*)+(?:\[[\w.-]+\])?", node, re.ASCII
        ):
            raise ValueError("Use a simple pytest ID such as tests/test_invoice.py::test_total")
        file, *classes, name = node.split("::")
        if file not in locations:
            raise ValueError(f"Required test is outside the declared test files: {file}")
        report, path = locations[file]
        module = path.removesuffix(".py").replace("/", ".")
        groups[report][node] = (path, ".".join([module, *classes]), name)
    return groups


def _required_files(requirements, *reports):
    paths = sorted({node.partition("::")[0] for name in reports for node in requirements[name]})
    if not paths:
        return ""
    return f"""
          for required in {shlex.join(paths)}; do
            if [ ! -f "$required" ] || [ -L "$required" ]; then
              echo "Missing or linked required test file $required" >&2
              exit 1
            fi
          done"""


def _tests(paths, requirements, report="tests"):
    command = ".venv/bin/python -m pytest"
    if report != "tests":
        # A configured pythonpath can put an unpackaged source tree ahead of the wheel.
        command = ".venv/bin/python -I -m pytest --import-mode=importlib -o pythonpath="
    check = ""
    if required := requirements[report]:
        check = f"""
          required = {required!r}
          observed = {{}}
          for case in tests:
              key = (case.get("file"), case.get("classname"), case.get("name"))
              observed.setdefault(key, []).append(case.find("skipped") is None)
          missing = [node for node, key in required.items()
                     if observed.get(key) != [True] or not Path(key[0]).is_file()]
          if missing:
              sys.exit("Expected one passing result for " + ", ".join(missing))"""
    return f"""          reports=$(mktemp -d "$RUNNER_TEMP/pytest.XXXXXXXX")
          {command} -o junit_family=xunit1 --junitxml="$reports/{report}.xml"
          python -I - "$reports/{report}.xml" <<'PY'
          import sys, tomllib
          from pathlib import Path
          from xml.etree import ElementTree
          expected = {paths!r}
          tool = tomllib.loads(Path("pyproject.toml").read_text("utf-8")).get("tool", {{}})
          declared = tool.get("pytest", {{}}).get("ini_options", {{}}).get("testpaths")
          if declared != expected:
              sys.exit("Declared testpaths changed. Review the required checks.")
          report = Path(sys.argv[1])
          if report.is_symlink() or not report.is_file():
              sys.exit("pytest did not write a fresh " + report.name + ". Check the test command and options.")
          tests = ElementTree.parse(report).findall(".//testcase")
          if any(case.find(tag) is not None for case in tests for tag in ("error", "failure")):
              sys.exit("The report contains failing tests"){check}
          passed = [Path(t.get("file")) for t in tests if t.get("file") and t.find("skipped") is None]
          for root in expected:
              if not any(p.is_relative_to(root) and ".." not in p.parts and p.is_file() for p in passed):
                  sys.exit("No passing test recorded for " + root)
          PY"""


def _consumer_step(provider, consumer, requirements, revision=None):
    if consumer is None:
        return ""
    folder, title, report = consumer.folder, consumer.name, "consumer"
    checkout = ""
    if revision:
        folder = f".previous/{folder}"
        title += f" at {revision[:12]}"
        report = "previous-consumer"
        checkout = f'''
      - name: Check space for the previous consumer
        run: test ! -e .previous && test ! -L .previous
      - name: Check out the reviewed consumer
        uses: actions/checkout@v7
        with:
          persist-credentials: false
          path: .previous
          ref: "{revision}"
      - name: Verify the consumer revision
        run: |
          test -d .previous/.git
          test "$(git -C .previous rev-parse HEAD)" = "{revision}"{_required_files(requirements, "previous-consumer")}'''
    lint = "\n          .venv/bin/ruff check ." if consumer.lint else ""
    return f"""{checkout}
      - name: Test the installed wheel with {title}
        shell: bash
        run: |
          set -euo pipefail
          cd "{folder}"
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
{_tests(consumer.paths, requirements, report)}
          {_WHEEL_CHECK}"""


def _workflow(python, script, package, manifests, consumer_steps, requirements):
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
        run: |{_required_files(requirements, "tests", "consumer")}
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
{_tests(package.paths, requirements)}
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
          {_WHEEL_CHECK}{consumer_steps}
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
    return _declarations(tomllib.loads(raw["pyproject.toml"]), files, folder)


def _previous(root, folder, revision):
    """Read the consumer declarations at one immutable ancestor without switching checkouts."""
    if (
        not folder
        or not re.fullmatch(r"[0-9a-f]{40}", revision)
        or _git(root, "rev-parse", "--show-prefix") != b"\n"
        or _git(root, "cat-file", "-t", revision) != b"commit\n"
        or _git(root, "merge-base", "--is-ancestor", revision, "HEAD") is None
    ):
        raise ValueError("Use the Git root, a consumer and a full commit ID in its history")
    if (root / ".previous").exists() or (root / ".previous").is_symlink():
        raise ValueError("The .previous checkout path is already in use")
    listing = _git(root, "ls-tree", "-r", "-l", "-z", f"{revision}:{folder}")
    files = {}
    for entry in (listing or b"").split(b"\0"):
        if entry:
            meta, path = entry.split(b"\t", 1)
            mode, _, oid, size = meta.split()
            if mode in (b"100644", b"100755"):
                files[path.decode()] = (oid.decode(), int(size))
    if "pyproject.toml" not in files or "uv.lock" not in files:
        raise ValueError("The previous consumer needs its own pyproject.toml and uv.lock")
    if any(
        p != "pyproject.toml" and PurePosixPath(p).name in {"pyproject.toml", "package.json"}
        for p in files
    ):
        raise ValueError("Review the nested packages in the previous consumer")
    oid, size = files["pyproject.toml"]
    if size > MAX_MANIFEST_BYTES:
        raise ValueError("The previous consumer manifest exceeds the input limit")
    raw = _git(root, "cat-file", "blob", oid)
    if not raw or len(raw) != size:
        raise ValueError("Cannot read the previous consumer manifest")
    return _declarations(tomllib.loads(raw.decode()), files, folder)


def _declarations(data, files, folder):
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
    test_files = frozenset(
        path
        for path in files
        if path.endswith(".py") and any(PurePosixPath(path).is_relative_to(root) for root in roots)
    )
    return _Package(folder, _name(name), project, paths, dev, "ruff" in groups | extra, test_files)


def _plan(root, files, python, script, folder, revision, required_tests):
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
    previous = _previous(root, folder, revision) if revision is not None else None
    consumer = None
    if folder:
        nested = {
            k.removeprefix(folder + "/"): v for k, v in files.items() if k.startswith(folder + "/")
        }
        consumer = _package(root / folder, nested, folder)
        if previous and previous.name != consumer.name:
            raise ValueError("The previous checkout must declare the same consumer")
        for client in (consumer, previous):
            if client:
                dependencies = _deps(client.project.get("dependencies", []), unconditional=True)
                if client.name == package.name or package.name not in dependencies:
                    raise ValueError(
                        "A separate consumer must always depend directly on the CLI package"
                    )
        if any(
            PurePosixPath(p).is_relative_to(folder) or PurePosixPath(folder).is_relative_to(p)
            for p in package.paths
        ):
            raise ValueError("Keep provider and consumer testpaths separate")
    names = {"pyproject.toml": package.project["name"]}
    if consumer:
        names[consumer.folder + "/pyproject.toml"] = consumer.project["name"]
    required = _requirements(required_tests, package, consumer, previous)
    steps = _consumer_step(package, consumer, required)
    steps += _consumer_step(package, previous, required, revision)
    return _workflow(python, script, package, names, steps, required), manifests


def propose(
    root: Path,
    python: str | None,
    script: str | None,
    *,
    consumer: str | None = None,
    consumer_baseline: str | None = None,
    required_tests: list[str] | None = None,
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
        workflow, manifests = _plan(
            root, snapshot.files, python, script, consumer, consumer_baseline, required_tests or []
        )
    except (ValueError, OSError) as error:
        return {"status": "needs_input", "reason": str(error)}
    except (AttributeError, TypeError):
        return {"status": "needs_input", "reason": "Check the project metadata structure"}
    review = "Confirm the Python version, required checks and installed --version command."
    if consumer_baseline:
        review += " Check that the pinned commit is trusted and still in use. Rehearse rollback separately."
    return {
        "status": "proposed",
        "workflow": DESTINATION,
        "revision": snapshot.revision,
        "consumer_baseline": consumer_baseline,
        "required_tests": required_tests or [],
        "inputs": {
            key: snapshot.files[key]
            for path in sorted(manifests)
            for key in (path, str(PurePosixPath(path).with_name("uv.lock")))
        },
        "review": review + " No deployment configured.",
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
    parser.add_argument("--consumer-baseline", help="Full Git commit ID of a consumer still in use")
    parser.add_argument(
        "--require-test",
        action="append",
        help="Require a passing pytest ID relative to the checkout. Repeat for more cases.",
    )
    parser.add_argument("--patch", action="store_true")
    args = parser.parse_args()
    result = propose(
        args.checkout.resolve(),
        args.python,
        args.version_command,
        consumer=args.consumer,
        consumer_baseline=args.consumer_baseline,
        required_tests=args.require_test,
    )
    if args.patch and "patch" not in result:
        parser.error(result["reason"])
    if args.patch:
        print(result["patch"], end="")
    else:
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
