"""Find checks to review locally without asking GitHub or executing project code."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from anaxigraph.analysis.delivery import capture_coverage
from anaxigraph.indexing.ci_evidence import capture_ci_evidence
from anaxigraph.indexing.discovery import discover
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
            for path in paths:
                if path == ".":
                    continue
                if not re.fullmatch(r"[\w][\w./-]*", path):
                    return None
                if path not in files and not any(p.startswith(path + "/") for p in files):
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
