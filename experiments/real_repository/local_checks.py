"""Find checks to review locally without asking GitHub or executing project code."""

from __future__ import annotations

import argparse
import json
import re
import tomllib
from pathlib import Path, PurePosixPath

from anaxigraph.analysis.delivery import capture_coverage
from anaxigraph.indexing.ci_evidence import capture_ci_evidence
from anaxigraph.indexing.discovery import capture_sources, discover
from anaxigraph.indexing.facts import is_test
from anaxigraph.indexing.package_metadata import MAX_MANIFEST_BYTES
from anaxigraph.indexing.redaction import redact


def read_workflow(snapshot, workflow):
    if (
        not re.fullmatch(r"\.github/workflows/[\w.-]+\.ya?ml", workflow)
        or redact(workflow) != workflow
    ):
        raise ValueError("Expected a mapped local workflow")
    captured = capture_ci_evidence(Path(snapshot.root), snapshot.files, [workflow])
    [pipeline] = captured["pipelines"]
    if pipeline["status"] != "parsed" or not pipeline["jobs"]:
        raise ValueError("Need a readable workflow with jobs")
    return pipeline, capture_coverage(captured)["partial_evidence"]


def _mapped_path(path, files):
    if path == ".":
        return True
    return (
        isinstance(path, str)
        and bool(re.fullmatch(r"[\w][\w./-]*", path))
        and redact(path) == path
        and (path in files or any(p.startswith(path + "/") for p in files))
    )


def _arguments(command, files):
    """Only recognize conventional checks and mapped paths. Never interpret shell syntax."""
    if not isinstance(command, str) or command != redact(command):
        return None
    parts = command.split(" ")
    args = parts[2:] if parts[:2] == ["uv", "run"] else parts
    if args and args[0] in {".venv/bin/ruff", ".venv/bin/mypy"}:
        args = [args[0].split("/")[-1], *args[1:]]
    match args:
        case ["ruff", "check", *paths] | ["ruff", "format", "--check", *paths] | ["mypy", *paths]:
            if not all(_mapped_path(path, files) for path in paths):
                return None
        case ["node", "--test" | "--check", path]:
            if path not in files or not re.fullmatch(r"[\w][\w./-]*\.[cm]?js", path):
                return None
        case ["python", path]:
            if path not in files or not re.fullmatch(r"scripts/(?:quality|check_\w+)\.py", path):
                return None
        case _:
            return None
    return parts


def _mypy_files(snapshot):
    root = Path(snapshot.root)
    for name in ("mypy.ini", ".mypy.ini"):
        if (root / name).exists() or (root / name).is_symlink():
            return None
    manifest = "pyproject.toml"
    source = capture_sources(root, [manifest], snapshot.files, maximum=MAX_MANIFEST_BYTES)
    tool = tomllib.loads(source[manifest]).get("tool")
    config = tool.get("mypy") if isinstance(tool, dict) else None
    if not isinstance(config, dict) or config.keys() & {"modules", "packages", "plugins"}:
        return None
    paths = config.get("files")
    if not isinstance(paths, list) or not 1 <= len(paths) <= 50:
        return None
    return paths if all(_mapped_path(path, snapshot.files) for path in paths) else None


def caller_types(snapshot, callers):
    """Compare paths with literal mypy roots, without inferring what ran in CI."""
    try:
        targets = _mypy_files(snapshot)
    except (OSError, ValueError, RecursionError):
        targets = None
    if not targets:
        return {
            "argv": None,
            "reason": "Need unambiguous literal [tool.mypy].files in pyproject.toml",
        }
    outside = {
        path
        for path in callers
        if path.endswith(".py") and not any(PurePosixPath(path).is_relative_to(t) for t in targets)
    }
    eligible = {
        path for path in outside if path in snapshot.files and _mapped_path(path, snapshot.files)
    }
    additional = sorted(eligible, key=lambda path: (is_test(path), path))[:3]
    # Command-line paths replace the defaults. Retain every original root in the comparison.
    argv = ["mypy", "--config-file", "pyproject.toml", *targets, *additional]
    return {
        "outside": len(outside),
        "test_paths_outside": sum(map(is_test, outside)),
        "unsupported": len(outside - eligible),
        "additional": additional,
        "argv": argv if additional else None,
        "limits": (
            "Compare these arguments locally with the original check on both revisions. "
            "Imports, exclusions, overrides and CI options can change what mypy checks. "
            "Review the configuration and retain all CI and consumer checks."
        ),
    }


def local_check(step, files):
    if step.get("inputs_partial") or step["working_directory"] != ".":
        return {"reason": "Incomplete inputs or a different working directory"}
    command = step.get("run")
    if "uses" in step or not isinstance(command, str):
        return {"reason": "Action or missing command"}
    if args := _arguments(command, files):
        return {"argv": args}
    target = None
    if re.fullmatch(r"tox run -e [\w-]+", command):
        target = "tox.ini"
    elif re.fullmatch(r"(\./)?scripts/(check|lint|test|coverage)", command):
        target = command.removeprefix("./")
    if target in files:
        return {"inspect": target, "reason": "Review delegated commands"}
    return {"reason": "Outside the supported local checks"}


def suggest(root, workflow):
    snapshot, _, diagnostics = discover(root, ())
    pipeline, partial = read_workflow(snapshot, workflow)
    jobs = pipeline["jobs"]
    steps = []
    for job in jobs:
        for step in job["steps"] or [None]:
            location = {
                "job_line": job["line"],
                "line": step["line"] if step else job["line"],
                "conditional": "if" in job or "if" in (step or {}),
                "matrix": "matrix" in (job.get("strategy") or {}),
            }
            result = local_check(step, snapshot.files) if step else {"reason": "No local steps"}
            steps.append(location | result)
    return {
        "revision": snapshot.revision,
        "dirty": snapshot.dirty,
        "snapshot_id": snapshot.id,
        "workflow": workflow,
        "partial_evidence": partial or bool(diagnostics),
        "jobs_omitted": pipeline["jobs_total"] - len(jobs),
        "steps_omitted_in_listed_jobs": sum(j["steps_total"] - len(j["steps"]) for j in jobs),
        "steps": steps,
        "limits": (
            "Review arguments, scripts and tools before running at the project root. "
            "Conditions, matrix values, setup, shells, cost and side effects are unverified. "
            "Keep all CI and consumer checks."
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("workflow", help="Path relative to the checkout root")
    args = parser.parse_args()
    try:
        print(json.dumps(suggest(args.checkout, args.workflow), indent=2))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
