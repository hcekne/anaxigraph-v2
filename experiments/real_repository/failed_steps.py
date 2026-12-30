"""Locate a failed static check in a captured workflow and suggest literal arguments."""

from __future__ import annotations

import re
from datetime import timedelta

from .ci_timing import _time
from .local_checks import local_check, read_workflow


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
    result = local_check(entry, files)
    if "reason" in result and "inspect" not in result:
        return result
    command = _logged(log, step)
    if not command or entry.get("run") != command:
        return {"reason": "No matching single command in the Bash step header"}
    return {"line": entry["line"]} | result


def match_checks(snapshot, job, run, logs):
    if (run["id"], run["run_attempt"], run["head_sha"]) != (
        job["run_id"],
        job["run_attempt"],
        snapshot.revision,
    ):
        raise ValueError("Run attempt differs from the checkout or job")
    workflow = run["path"]
    pipeline, _ = read_workflow(snapshot, workflow)
    jobs = pipeline["jobs"]
    if pipeline["jobs_truncated"] or any(item["steps_truncated"] for item in jobs):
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
