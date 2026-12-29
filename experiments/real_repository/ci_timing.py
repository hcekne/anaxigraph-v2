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


def _carried_job(job: dict, previous: list[dict]) -> dict:
    """A partial rerun can copy a completed job under a new ID and creation time."""
    matches = [old for old in previous if old["name"] == job["name"]]
    fields = ("runner_id", "labels", "started_at", "completed_at", "steps", "conclusion")
    if (
        len(matches) != 1
        or job["conclusion"] != "success"
        or not job.get("runner_id")
        or not job["steps"]
        or _time(job["completed_at"]) > _time(job["created_at"])
        or any(job[k] != matches[0].get(k) for k in fields)
    ):
        raise ValueError("Reversed queue clock without one matching earlier success")
    return {"attempt": matches[0]["run_attempt"], "job": matches[0]["id"]}


def _job(job: dict, run: dict, previous: list[dict]) -> dict:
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
    result = {
        "id": job["id"],
        "name": job["name"],
        "labels": job["labels"],
        "outcome": outcome,
        "seconds": duration,
        "finished": finished,
        "steps": steps,
        "queued_seconds": None,
    }
    if duration is not None:
        if run["run_attempt"] > 1 and _time(started) < _time(run["created_at"]):
            if not job.get("created_at") or _time(finished) > _time(run["created_at"]):
                raise ValueError("Cannot attribute job to this attempt")
            result["carried_from"] = _carried_job(job, previous)
        elif job.get("created_at"):
            result["queued_seconds"] = _seconds(job["created_at"], started)
    return result


def measure(run: dict, jobs: dict, workflow_sha256: str) -> dict:
    return _measure(run, jobs, workflow_sha256, [])


def measure_attempts(records: list[dict]) -> list[dict]:
    """Match prior jobs only within the same revision, workflow and consecutive attempts."""
    seen = {}
    rows = []
    for record in sorted(records, key=lambda r: r["run"]["run_attempt"]):
        run = record["run"]
        key = (
            run["repository"]["full_name"],
            run["id"],
            run["path"],
            run["head_sha"],
            record["workflow_sha256"],
        )
        attempt = run["run_attempt"]
        if (key, attempt) in seen:
            raise ValueError("Repeated workflow attempt")
        previous = seen.get((key, attempt - 1), [])
        rows.append(_measure(**record, previous=previous))
        seen[key, attempt] = record["jobs"]["jobs"]
    return rows


def _measure(run: dict, jobs: dict, workflow_sha256: str, previous: list[dict]) -> dict:
    """One attempt. The caller supplies the workflow digest from the recorded revision."""
    if not re.fullmatch("[0-9a-f]{64}", workflow_sha256):
        raise ValueError("Missing workflow identity")
    rows = [_job(job, run, previous) for job in jobs["jobs"]]
    if not rows or len(rows) != jobs["total_count"] or len({j["id"] for j in rows}) != len(rows):
        raise ValueError("Missing or repeated job records")
    reused = [j["carried_from"]["job"] for j in rows if "carried_from" in j]
    if len(set(reused)) != len(reused):
        raise ValueError("Repeated earlier job")
    active = [j for j in rows if j["outcome"] != "skipped" and "carried_from" not in j]
    finished = [j["finished"] for j in active if j["finished"]]
    end = max(finished, key=_time) if finished and len(finished) == len(active) else None
    amounts = [j["seconds"] for j in active]
    created = run["created_at"]
    failed = [
        (step["finished"], job["name"], step["name"])
        for job in active
        for step in job["steps"]
        if step["outcome"] == "failure" and step["finished"]
    ]
    first = min(failed, key=lambda row: _time(row[0])) if failed else None
    if end and run["conclusion"]:
        _seconds(end, run["updated_at"])
    return {
        "repository": run["repository"]["full_name"],
        "head_repository": (run.get("head_repository") or {}).get("full_name"),
        "branch": run.get("head_branch"),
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
        "last": [j["name"] for j in active if end and j["finished"] == end],
        "first_failed_step": {
            "job": first[1],
            "step": first[2],
            "after_seconds": _seconds(created, first[0]),
        }
        if first
        else None,
        "jobs": rows,
    }


def _checks_passed(group: list[dict], required_jobs: set[str] | None) -> bool:
    observed = {j["name"] for row in group for j in row["jobs"] if j["outcome"] != "skipped"}
    expected = required_jobs
    if expected is None:
        expected = {j["name"] for row in group for j in row["jobs"]}
    if not expected or observed != expected:
        return False
    results = [(j["name"], j["outcome"]) for j in group[-1]["jobs"] if j["name"] in expected]
    return Counter(results) == Counter((name, "success") for name in expected)


def required_wait(
    attempts: list[dict], required: set[str] | None, required_jobs: set[str] | None = None
) -> dict:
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
            or not _checks_passed(group, required_jobs)
            or any(_time(a["finished"]) > _time(b["finished"]) for a, b in zip(group, group[1:]))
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


def _retry(previous: dict, current: dict) -> dict:
    end = previous["finished"]
    gap = (
        _seconds(end, current["created"])
        if end and _time(end) <= _time(current["created"])
        else None
    )
    return {
        "attempt": current["attempt"],
        "gap_seconds": gap,
        "wait_seconds": current["wait_seconds"],
        "runner_seconds": current["runner_seconds"],
        "carried_jobs": [j["name"] for j in current["jobs"] if "carried_from" in j],
    }


def feedback(history: list[dict], required_jobs: set[str] | None = None) -> dict:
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
                    "reruns": [_retry(a, b) for a, b in zip(attempts, attempts[1:])],
                    "until_first_success_seconds": required_wait(
                        attempts[:first_success], {first["workflow"]}, required_jobs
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


def api_bytes(path: str) -> bytes:
    return subprocess.check_output(["gh", "api", "repos/" + path], timeout=60)


def _api(path: str) -> dict:
    return json.loads(api_bytes(path))


def fetch_attempts(repository: str, identity: int) -> list[dict]:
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
        run = latest if latest["run_attempt"] == 1 else _api(attempt)
        if (
            run["repository"]["full_name"],
            run["id"],
            run["path"],
            run["head_sha"],
            run["run_attempt"],
        ) != (repository, identity, workflow, revision, n):
            raise ValueError("Different run, attempt or workflow returned")
        rows.append(
            dict(run=run, jobs=_api(attempt + "/jobs?per_page=100"), workflow_sha256=digest)
        )
    return rows


def fetch(repository: str, identity: int) -> list[dict]:
    return measure_attempts(fetch_attempts(repository, identity))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--github", metavar="OWNER/REPO", help="Read run IDs via the gh CLI")
    parser.add_argument(
        "--feedback", action="store_true", help="Summarize first failures and retries"
    )
    parser.add_argument(
        "--required-job",
        action="append",
        help="With --feedback, name each required job. All others must be skipped.",
    )
    parser.add_argument("records", nargs="+", help="Local evidence files or GitHub run IDs")
    args = parser.parse_args()
    if args.required_job and not args.feedback:
        parser.error("--required-job needs --feedback")
    if args.github:
        rows = [a for record in args.records for a in fetch(args.github, int(record))]
    else:
        rows = measure_attempts([json.loads(Path(p).read_text()) for p in args.records])
    expected = set(args.required_job) if args.required_job else None
    print(json.dumps(feedback(rows, expected) if args.feedback else rows, indent=2))


if __name__ == "__main__":
    main()
