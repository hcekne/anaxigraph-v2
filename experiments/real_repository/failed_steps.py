"""Locate a failed static check in a captured workflow and suggest literal arguments."""

from __future__ import annotations

import re
from datetime import timedelta
from pathlib import Path

from anaxigraph.indexing.ci_evidence import capture_ci_evidence
from anaxigraph.indexing.redaction import redact

from .ci_timing import _time


def _arguments(command, files):
    """Only recognize conventional checks and mapped paths. Never interpret shell syntax."""
    if not isinstance(command, str) or command != redact(command):
        return None
    parts = command.split(" ")
    args = parts[2:] if parts[:2] == ["uv", "run"] else parts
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


def _logged(raw, step):
    """Require a single Bash command in the step header, before project output."""
    lines = raw.decode(errors="replace").split("\n", 3)
    if len(lines) < 3:
        return None
    stamp, _, group = lines[0].rstrip("\r").partition(" ")
    script, shell = (s.rstrip("\r").partition(" ")[2] for s in lines[1:3])
    command = group.removeprefix("##[group]Run ")
    if command == group or shell != "shell: /usr/bin/bash -e {0}":
        return None
    if re.sub(r"\x1b\[[\d;]*m", "", script) != command:
        return None
    start, end = _time(step["started_at"]), _time(step["completed_at"])
    if not start <= _time(stamp) < end + timedelta(seconds=1):
        return None
    return command


def _check(step, jobs, checkout, log, files):
    # Match both positions. GitHub includes its own setup before the declared steps.
    index = step["number"] - 2
    source = checkout["number"] - 2
    candidates = [
        item["steps"][index]
        for item in jobs
        if 0 <= source < index < len(item["steps"])
        and "Run " + str(item["steps"][source].get("uses", "")) == checkout["name"]
    ]
    if len(candidates) != 1:
        return {"reason": "Cannot identify a single matching job and step"}
    [entry] = candidates
    if entry["working_directory"] != "." or entry.get("inputs_partial"):
        return {"reason": "Incomplete inputs or a different working directory"}
    command = _logged(log, step)
    if not command or entry.get("run") != command:
        return {"reason": "No matching single command in the Bash step header"}
    args = _arguments(entry["run"], files)
    if not args:
        return {"reason": "Outside the supported local checks"}
    return {"line": entry["line"], "argv": args}


def match_checks(snapshot, job, run, logs):
    if (run["id"], run["run_attempt"], run["head_sha"]) != (
        job["run_id"],
        job["run_attempt"],
        snapshot.revision,
    ):
        raise ValueError("Run attempt differs from the checkout or job")
    workflow = run["path"]
    if (
        not re.fullmatch(r"\.github/workflows/[\w.-]+\.ya?ml", workflow)
        or redact(workflow) != workflow
    ):
        raise ValueError("Expected a mapped local workflow")
    captured = capture_ci_evidence(Path(snapshot.root), snapshot.files, [workflow])
    [pipeline] = captured["pipelines"]
    jobs = pipeline.get("jobs", [])
    if (
        pipeline["status"] != "parsed"
        or pipeline["jobs_truncated"]
        or any(item["steps_truncated"] for item in jobs)
    ):
        raise ValueError("Need a complete step inventory")
    [checkout] = [s for s in job["steps"] if s["number"] == min(logs)]
    checks = []
    for step in job["steps"]:
        if step["conclusion"] != "failure" or step["status"] != "completed":
            continue
        number = step["number"]
        match = _check(step, jobs, checkout, logs[number], snapshot.files)
        checks.append({"number": number, "argv": None} | match)
    return {
        "workflow": workflow,
        "steps": checks,
        "limits": (
            "Review before running at the project root. Match requires one literal declaration "
            "and the recorded step header. A null command needs inspection. Runner setup "
            "and side effects are unverified."
        ),
    }
