"""Read supplied GitHub Actions attempts. Job time and elapsed time answer different questions."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import re
import subprocess
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from statistics import median


def _time(value: str) -> datetime:
    stamp = datetime.fromisoformat(value)
    if stamp.utcoffset() is None:
        raise ValueError("Need a time zone")
    return stamp


def _seconds(start: str, end: str) -> float:
    elapsed = (_time(end) - _time(start)).total_seconds()
    if elapsed < 0:
        raise ValueError("Reversed clock interval")
    return elapsed


def _job(job: dict, run: dict) -> dict:
    if (job["run_id"], job["run_attempt"], job["head_sha"]) != (
        run["id"],
        run["run_attempt"],
        run["head_sha"],
    ):
        raise ValueError("Job belongs to a different run, attempt or source revision")
    outcome = job["conclusion"]
    started, finished = job["started_at"], job["completed_at"]
    duration = (
        _seconds(started, finished) if started and finished and outcome != "skipped" else None
    )
    steps = []
    for step in job["steps"]:
        start, end = step["started_at"], step["completed_at"]
        seconds = None
        if start and end and step["conclusion"] != "skipped":
            seconds = _seconds(start, end)
            if duration is not None:
                _seconds(started, start)
                _seconds(end, finished)
        steps.append(
            {
                "name": step["name"],
                "outcome": step["conclusion"],
                "seconds": seconds,
                "finished": end,
            }
        )
    return {
        "id": job["id"],
        "name": job["name"],
        "labels": job["labels"],
        "outcome": outcome,
        "seconds": duration,
        "finished": finished,
        "steps": steps,
        "queued_seconds": _seconds(job["created_at"], started)
        if job.get("created_at") and started and duration is not None
        else None,
    }


def measure(run: dict, jobs: dict, workflow_sha256: str) -> dict:
    """One attempt. The caller supplies the workflow digest from the recorded revision."""
    if not re.fullmatch("[0-9a-f]{64}", workflow_sha256):
        raise ValueError("Missing workflow identity")
    rows = [_job(job, run) for job in jobs["jobs"]]
    if not rows or len(rows) != jobs["total_count"] or len({j["id"] for j in rows}) != len(rows):
        raise ValueError("Missing or repeated job records")
    finished = [j["finished"] for j in rows if j["finished"]]
    end = max(finished, key=_time) if len(finished) == len(rows) else None
    amounts = [j["seconds"] for j in rows]
    created = run["created_at"]
    failed = [
        (step["finished"], job["name"], step["name"])
        for job in rows
        for step in job["steps"]
        if step["outcome"] == "failure" and step["finished"]
    ]
    first = min(failed, key=lambda row: _time(row[0])) if failed else None
    if end and run["conclusion"]:
        _seconds(end, run["updated_at"])
    return {
        "repository": run["repository"]["full_name"],
        "workflow": run["path"],
        "workflow_sha256": workflow_sha256,
        "revision": run["head_sha"],
        "run": run["id"],
        "attempt": run["run_attempt"],
        "event": run["event"],
        "outcome": run["conclusion"],
        "created": created,
        "finished": end,
        "workflow_seconds": _seconds(created, run["updated_at"]) if run["conclusion"] else None,
        "wait_seconds": _seconds(created, end) if end else None,
        "runner_seconds": sum(amounts) if None not in amounts else None,
        "last": [j["name"] for j in rows if end and j["finished"] == end],
        "first_failed_step": {
            "job": first[1],
            "step": first[2],
            "after_seconds": _seconds(created, first[0]),
        }
        if first
        else None,
        "jobs": rows,
    }


def required_wait(attempts: list[dict], required: set[str] | None) -> dict:
    """From first submission to last required job, including waits between attempts."""
    unknown = {"wait_seconds": None, "first_pass": None, "last": None}
    selected = [a for a in attempts if required and a["workflow"] in required]
    if not required or {a["workflow"] for a in selected} != required:
        return unknown
    if len({(a["repository"], a["revision"]) for a in selected}) != 1:
        raise ValueError("Required workflows must check the same source")
    final = []
    for path in sorted(required):
        group = sorted((a for a in selected if a["workflow"] == path), key=lambda a: a["attempt"])
        if (
            len({(a["run"], a["workflow_sha256"]) for a in group}) != 1
            or [a["attempt"] for a in group] != list(range(1, len(group) + 1))
            or any(not a["finished"] or not a["outcome"] for a in group)
            or group[-1]["outcome"] != "success"
            or any(j["outcome"] != "success" for j in group[-1]["jobs"])
        ):
            return unknown
        final.append(group[-1])
    start = min(_time(a["created"]) for a in selected)
    end = max(_time(a["finished"]) for a in final)
    return {
        "wait_seconds": (end - start).total_seconds(),
        "first_pass": len(selected) == len(final),
        "last": sorted(a["workflow"] for a in final if _time(a["finished"]) == end),
    }


def feedback(history: list[dict]) -> dict:
    """Where did failures first surface? A retried run is still one initial outcome."""
    by_run = defaultdict(list)
    for row in history:
        by_run[row["run"]].append(row)
    if len({(a["repository"], a["workflow"]) for a in history}) > 1:
        raise ValueError("Choose one repository and workflow")
    outcomes = Counter()
    failed = []
    retries = []
    for run, rows in sorted(by_run.items()):
        attempts = sorted(rows, key=lambda row: row["attempt"])
        if [r["attempt"] for r in attempts] != list(range(1, len(rows) + 1)) or len(
            {(r["revision"], r["workflow_sha256"]) for r in rows}
        ) != 1:
            raise ValueError(f"Missing, repeated or mismatched attempts for {run}")
        first = attempts[0]
        outcomes[first["outcome"] or "unfinished"] += 1
        if first["outcome"] == "failure":
            failed.append(
                {
                    "run": run,
                    "revision": first["revision"],
                    "first_failed_step": first["first_failed_step"],
                }
            )
        if len(attempts) > 1:
            first_success = next(
                (r["attempt"] for r in attempts if r["outcome"] == "success"), None
            )
            retries.append(
                {
                    "run": run,
                    "outcomes": [r["outcome"] for r in attempts],
                    "until_first_success_seconds": required_wait(
                        attempts[:first_success], {first["workflow"]}
                    )["wait_seconds"],
                }
            )
    timed = [r["first_failed_step"] for r in failed if r["first_failed_step"]]
    return {
        "runs": len(by_run),
        "first_attempts": dict(outcomes),
        "retries": retries,
        "failures": failed,
        "with_step_timing": len(timed),
        "median_first_failed_step_seconds": median(s["after_seconds"] for s in timed)
        if timed
        else None,
        "first_failed_steps": dict(Counter(s["step"] for s in timed)),
        "limits": "A failed step may group several commands. Inspect its logs. Reruns do not measure repairs or distinct defects.",
    }


def opportunity(attempts: list[dict], review: dict, name: str) -> dict:
    """Screen a step on the last job. It may overlap other work. Savings are still unknown."""
    if not attempts:
        raise ValueError("Need matching run history")
    samples = []
    seen = set()
    for row in attempts:
        if (
            row["repository"] != review["repository"]
            or row["workflow"] != review["workflow"]
            or row["workflow_sha256"] != review["sha256"]
            or not re.fullmatch("[0-9a-f]{40}", row["revision"])
            or row["run"] in seen
            or row["attempt"] != 1
            or row["outcome"] != "success"
            or row["wait_seconds"] is None
            or row["runner_seconds"] is None
            or any(j["outcome"] != "success" for j in row["jobs"])
        ):
            raise ValueError("Need distinct successful first attempts for the reviewed workflow")
        seen.add(row["run"])
        matches = [j for j in row["jobs"] if j["name"] == name]
        if len(matches) != 1:
            raise ValueError("Missing or ambiguous measured job")
        job = matches[0]
        steps = [s for s in job["steps"] if s["name"] == review["move"]]
        if (
            len(steps) != 1
            or steps[0]["outcome"] != "success"
            or not isinstance(steps[0]["seconds"], (int, float))
            or not 0 <= steps[0]["seconds"] <= row["runner_seconds"]
        ):
            raise ValueError("Missing or ambiguous check timing")
        finish_gap = (
            min(
                (_seconds(j["finished"], job["finished"]) for j in row["jobs"] if j is not job),
                default=row["wait_seconds"],
            )
            if row["last"] == [name]
            else 0
        )
        samples.append((steps[0]["seconds"], min(steps[0]["seconds"], finish_gap)))
    return {
        "attempts": len(attempts),
        "job": name,
        "last_alone": sum(a["last"] == [name] for a in attempts),
        "median_workflow_seconds": median(a["workflow_seconds"] for a in attempts),
        "median_wait_seconds": median(a["wait_seconds"] for a in attempts),
        "median_runner_seconds": median(a["runner_seconds"] for a in attempts),
        "median_check_seconds": median(s[0] for s in samples),
        "median_overlap_ceiling_seconds": median(s[1] for s in samples),
        "measured_saving_seconds": None,
    }


def _api(path: str) -> dict:
    return json.loads(subprocess.check_output(["gh", "api", "repos/" + path], timeout=60))


def fetch(repository: str, identity: int) -> list[dict]:
    """Read all attempts and the declaration at their revision. No dispatch or checkout."""
    if not re.fullmatch(r"[\w-]+/[\w.-]+", repository) or identity < 1:
        raise ValueError("Expected OWNER/REPO and a positive run ID")
    path = f"{repository}/actions/runs/{identity}"
    latest = _api(path)
    workflow, revision = latest["path"], latest["head_sha"]
    if not re.fullmatch(r"\.github/workflows/[\w.-]+\.ya?ml", workflow) or not re.fullmatch(
        r"[0-9a-f]{40}", revision
    ):
        raise ValueError("Need a local workflow at a specific revision")
    source = _api(f"{repository}/contents/{workflow}?ref={revision}")
    digest = hashlib.sha256(base64.b64decode(source["content"])).hexdigest()
    rows = []
    for n in range(1, latest["run_attempt"] + 1):
        attempt = f"{path}/attempts/{n}"
        run = latest if n == latest["run_attempt"] else _api(attempt)
        if (
            run["repository"]["full_name"],
            run["id"],
            run["path"],
            run["head_sha"],
            run["run_attempt"],
        ) != (repository, identity, workflow, revision, n):
            raise ValueError("Different run, attempt or workflow returned")
        rows.append(measure(run, _api(attempt + "/jobs?per_page=100"), digest))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--github", metavar="OWNER/REPO", help="Read run IDs via the gh CLI")
    parser.add_argument(
        "--feedback", action="store_true", help="Summarize first failures and retries"
    )
    parser.add_argument("records", nargs="+", help="Local evidence files or GitHub run IDs")
    args = parser.parse_args()
    if args.github:
        rows = [a for record in args.records for a in fetch(args.github, int(record))]
    else:
        rows = [measure(**json.loads(Path(p).read_text())) for p in args.records]
    print(json.dumps(feedback(rows) if args.feedback else rows, indent=2))


if __name__ == "__main__":
    main()
