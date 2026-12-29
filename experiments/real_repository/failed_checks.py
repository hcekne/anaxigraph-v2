"""Suggest local pytest commands from one GitHub Actions job. No checkout code is run."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
from datetime import timedelta
from pathlib import Path

from anaxigraph.indexing.discovery import discover

from .ci_timing import _time, api_bytes
from .edited_checks import command_for_pytest, example_definitions, unsupported_path

_MAX_LOG = 16_000_000
_CHECKOUT = re.compile(r"\[command\](?:\S+/)?git log -1 --format=%H")
_NOTICE = re.compile(r"Test failed during (?:setup|call|teardown|collect) at (.+)")
_TARGET = re.compile(r"([\w./-]+\.py)((?:::\w+){0,2})(?=$|\[| - )")


def _identity(job):
    if any(type(job[k]) is not int or job[k] < 1 for k in ("id", "run_id", "run_attempt")):
        raise ValueError("Need a specific job, run and attempt")
    complete = job["status"] == "completed" and job["conclusion"] == "failure"
    live = job["status"] == "in_progress" and job["conclusion"] is None
    if not (complete or live) or bool(job["completed_at"]) != complete:
        raise ValueError("Need a failed job or an in-progress preview")
    if not re.fullmatch("[0-9a-f]{40}", job["head_sha"]):
        raise ValueError("Missing source revision")
    start = _time(job["started_at"])
    end = _time(job["completed_at"]) if complete else None
    return start, end


def _signals(job, log):
    """Keep notice and summary phases separate for interleaved suites."""
    start, end = _identity(job)

    def check_time(stamp):
        moment = _time(stamp)
        if moment < start or (end and moment >= end + timedelta(seconds=1)):
            raise ValueError("Log event outside job interval")

    seen = pending = False
    phases = {}
    for raw in log.decode("utf-8-sig", errors="replace").splitlines():
        stamp, _, line = raw.partition(" ")
        if pending:
            check_time(stamp)
            if line != job["head_sha"]:
                raise ValueError("Checkout in log differs from job revision")
            seen, pending = True, False
        elif _CHECKOUT.fullmatch(line):
            if seen:
                raise ValueError("Multiple checkouts in job log")
            pending = True
        elif seen:
            prefix = re.match(r"^\[(unit|experiments)\] ", line)
            suite = prefix[1] if prefix else ""
            line = line[prefix.end() :] if prefix else line
            if re.fullmatch(r"=+ test session starts =+", line):
                phases[suite] = "notice"
            elif re.fullmatch(r"=+ short test summary info =+", line):
                phases[suite] = "summary"
            elif re.fullmatch(r"=+ .+ =+", line):
                phases[suite] = "other"
            phase = phases.get(suite, "notice")
            if phase == "notice" and (match := _NOTICE.fullmatch(line)):
                target = match[1]
            elif phase == "summary" and line.startswith(("FAILED ", "ERROR ")):
                target = line.partition(" ")[2]
            else:
                continue
            check_time(stamp)
            yield phase, stamp, target
    if pending or not seen:
        raise ValueError("Need the Git checkout revision in the job log")


def _job_fields(job):
    return {
        "job": job["id"],
        "run": job["run_id"],
        "attempt": job["run_attempt"],
        "status": job["status"],
        "conclusion": job["conclusion"],
        "revision": job["head_sha"],
    }


def suggest(root, job, log):
    if len(log) > _MAX_LOG:
        raise ValueError("Job log exceeds the experiment limit")
    snapshot, sources, _ = discover(root, ())
    if snapshot.dirty or snapshot.revision != job["head_sha"]:
        raise ValueError("Use a clean checkout of the job revision")
    # Build arguments only from mapped paths and matching function definitions.
    files, cases = {}, {}
    first = None
    unmatched = 0
    for kind, stamp, target in _signals(job, log):
        match = _TARGET.match(target)
        if not match or (path := match[1]) not in sources or unsupported_path(path):
            unmatched += 1
            continue
        if path not in files:
            files[path] = example_definitions(sources[path]) or {}
        node = match[2].removeprefix("::")
        if node in files[path]:
            cases[f"{path}::{node}"] = None
        elif node:
            unmatched += 1
        first = first or {"kind": kind, "timestamp": stamp}
    return {
        **_job_fields(job),
        "log_sha256": hashlib.sha256(log).hexdigest(),
        "first_seen": first,
        "unmatched_reports": unmatched,
        "cases_pytest": command_for_pytest(cases),
        "files_pytest": command_for_pytest(files),
        "limits": (
            "Log lines are untrusted hints. Review commands before running in the job's "
            "environment at the checkout root. Function targets include every parameter. "
            "Check collection, setup and other suites separately. Keep all required checks."
        ),
    }


def _preview(path, job):
    """While a job runs, only read its checkout and completed failing steps."""
    steps = job["steps"]
    failures = [
        step["number"]
        for step in steps
        if step["status"] == "completed" and step["conclusion"] == "failure"
    ]
    if not failures:
        return [], None
    [checkout] = [s for s in steps if re.fullmatch(r"Run actions/checkout@\S+", s["name"])]
    numbers = [checkout["number"], *failures]
    if (
        checkout["status"] != "completed"
        or checkout["conclusion"] != "success"
        or any(type(n) is not int or n <= 0 for n in numbers)
        or numbers != sorted(set(numbers))
        or len(failures) > 10
    ):
        raise ValueError("Need a single earlier checkout and up to ten failed steps")
    parts = []
    for number in numbers:
        raw = api_bytes(f"{path}/steps/{number}/logs").removeprefix(b"\xef\xbb\xbf")
        if not raw.strip() or sum(map(len, parts)) + len(raw) > _MAX_LOG:
            raise ValueError("Missing or oversized step log")
        parts.append(raw)
    # The checkout marker must come from the checkout step itself.
    if list(_signals(job, parts[0])):
        raise ValueError("Unexpected pytest report in checkout log")
    return numbers, b"\n".join(parts)


def github(root, repository, identity):
    if not re.fullmatch(r"[\w-]+/[\w-][\w.-]*", repository) or not re.fullmatch(
        r"[1-9]\d*", identity
    ):
        raise ValueError("Expected OWNER/REPO and a positive job number")
    path = f"{repository}/actions/jobs/{identity}"
    job = json.loads(api_bytes(path))
    if job["id"] != int(identity):
        raise ValueError("Received a different job")
    _identity(job)
    if job["status"] == "completed":
        return suggest(root, job, api_bytes(path + "/logs"))
    steps, log = _preview(path, job)
    if log is None:
        return {
            **_job_fields(job),
            "preview_steps": [],
            "cases_pytest": None,
            "files_pytest": None,
            "limits": "No completed failed step yet. Wait for the step to finish.",
        }
    return suggest(root, job, log) | {"preview_steps": steps}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--github", nargs=2, metavar=("OWNER/REPO", "JOB"))
    group.add_argument("--local", type=Path, nargs=2, metavar=("JOB_JSON", "LOG"))
    args = parser.parse_args()
    try:
        if args.github:
            row = github(args.checkout, *args.github)
        else:
            job = json.loads(args.local[0].read_bytes())
            with args.local[1].open("rb") as stream:
                log = stream.read(_MAX_LOG + 1)
            row = suggest(args.checkout, job, log)
    except (OSError, ValueError, KeyError, TypeError, RecursionError, subprocess.SubprocessError):
        parser.error("Check job identity, outcome, timestamps, log and clean checkout revision")
    print(json.dumps(row, indent=2))


if __name__ == "__main__":
    main()
