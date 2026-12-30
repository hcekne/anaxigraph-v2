"""Model faster tests and identify which results must arrive earlier on independent CI jobs."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import re
import subprocess
import zipfile
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from statistics import median

from anaxigraph.indexing.test_record import FORMAT

from .ci_timing import api_bytes, fetch_attempts, measure, required_wait


def _record(base, artifact, run, suite):
    source = artifact["workflow_run"]
    if (
        source["id"] != run["id"]
        or source["repository_id"] != run["repository"]["id"]
        or source["head_sha"] != run["head_sha"]
        or artifact["expired"]
        or artifact["size_in_bytes"] > 16_000_000
    ):
        raise ValueError("Need a current artifact from the same run")
    data = api_bytes(f"{base}/artifacts/{int(artifact['id'])}/zip")
    if artifact["digest"] != "sha256:" + hashlib.sha256(data).hexdigest():
        raise ValueError("Artifact digest mismatch")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if archive.namelist() != [f"{suite}.json"] or archive.infolist()[0].file_size > 64_000_000:
            raise ValueError("Expected one bounded suite record")
        return json.loads(archive.read(archive.infolist()[0]))


def _offsets(log):
    rows = re.findall(
        rb"^\S+Z ([\w.-]+) finished after (\d+) seconds with exit code (\d+)\r?$",
        log,
        re.MULTILINE,
    )
    times = {name.decode(): int(elapsed) for name, elapsed, code in rows if code == b"0"}
    if not times or len(times) != len(rows):
        raise ValueError("Need distinct successful suite reports")
    return times


def github_sample(review, identity):
    """Read this workflow's timed suites and artifacts without executing checkout contents."""
    repository = review["repository"]
    attempts = fetch_attempts(repository, identity)
    if len(attempts) != 1:
        raise ValueError("Cannot attribute artifacts across retries")
    attempt = attempts[0]
    base = f"{repository}/actions"
    listing = json.loads(api_bytes(f"{base}/runs/{identity}/artifacts?per_page=100"))
    by_name = {a["name"]: a for a in listing["artifacts"]}
    if len(by_name) != listing["total_count"] or len(by_name) != len(listing["artifacts"]):
        raise ValueError("Missing or repeated artifacts")
    reports = []
    for job in attempt["jobs"]["jobs"]:
        spec = review["jobs"].get(job["name"])
        if spec is not None:
            artifact = by_name.get(spec["artifact"])
            if not artifact:
                raise ValueError("Missing suite artifact")
            reports.append(
                {
                    "job_id": job["id"],
                    "record": _record(base, artifact, attempt["run"], review["suite"]),
                    "finished_after_seconds": _offsets(
                        api_bytes(f"{base}/jobs/{int(job['id'])}/logs")
                    ),
                }
            )
    return {"attempt": attempt, "reports": reports}


def _duration(value):
    return type(value) in (int, float) and value >= 0 and math.isfinite(value)


def _times(record, revision, suite, python, seen):
    source = record["provenance"]
    identity = source.get("run_id")
    if (
        record["format"] != FORMAT
        or record["suite"] != suite
        or record["revision"] != revision
        or record["failed"]
        or record["failed_cases"]
        or source["status"] != "verified"
        or not source["environment"]["python"].startswith(python + ".")
        or not identity
        or identity in seen
    ):
        raise ValueError("Need distinct passing test records matching the revision and runtime")
    seen.add(identity)
    return file_times(record)


def file_times(record):
    """Associate each recorded test file with one finite duration from that run."""
    names, seconds = record.get("tests"), record.get("seconds")
    if (
        not names
        or not isinstance(names, list)
        or not isinstance(seconds, list)
        or any(not isinstance(p, str) or not p or p not in record["files"] for p in names)
        or len(set(names)) != len(names)
        or len(names) != len(seconds)
        or not all(map(_duration, seconds))
    ):
        raise ValueError("Missing, duplicated or invalid file times")
    return dict(zip(names, seconds, strict=True))


def _validate_inputs(review):
    if "runner_inputs" not in review:
        return
    inputs = review["runner_inputs"]
    if (
        not isinstance(inputs, dict)
        or not inputs
        or review["workflow"] in inputs
        or any(
            not isinstance(path, str)
            or "\\" in path
            or any(part in {"", ".", ".."} for part in path.split("/"))
            or not isinstance(digest, str)
            or not re.fullmatch("[0-9a-f]{64}", digest)
            for path, digest in inputs.items()
        )
    ):
        raise ValueError("runner_inputs must map separate repository paths to SHA-256 digests")


def _overlap(job, report, review, revision, seen):
    spec = review["jobs"][job["name"]]
    steps = [step for step in job["steps"] if step["name"] == review["step"]]
    if len(steps) != 1 or steps[0]["outcome"] != "success" or not _duration(steps[0]["seconds"]):
        raise ValueError("Need one measured successful suite step")
    suite = review["suite"]
    offsets = report["finished_after_seconds"]
    # A peer can start later. Its finish still uses the same step clock.
    if (
        Counter(offsets.keys()) != Counter([suite, *spec["peers"]])
        or not all(map(_duration, offsets.values()))
        or abs(max(offsets.values()) - steps[0]["seconds"]) > 1
    ):
        raise ValueError("Supply every finish offset from the same step clock")
    times = _times(report["record"], revision, suite, spec["python"], seen)
    files = report["record"]["files"]
    # Older reviews could use records omitting the independently supplied workflow.
    if "runner_inputs" in review or review["workflow"] in files:
        expected = {review["workflow"]: review["sha256"], **review.get("runner_inputs", {})}
        for path, digest in expected.items():
            if files.get(path) != digest:
                raise ValueError(f"Job {job['id']} has a missing or different {path}")
    if sum(times.values()) > offsets[suite] + 1:
        raise ValueError("Serial test times exceed the elapsed suite time")
    other = max((offsets[peer] for peer in spec["peers"]), default=0)
    return times, max(0, offsets[suite] - other), steps[0]


def _earlier_job(seconds, offsets):
    """Preserve work after the last suite. Every result must meet the new deadline."""
    deadline = max(offsets.values(), default=0) - seconds
    return {
        "earlier_s": seconds,
        "suites": {name: end - deadline for name, end in offsets.items() if end > deadline},
        "outside_suites_s": max(0, -deadline),
    }


def _sample(review, sample, seen, earlier=None):
    attempt = measure(**sample["attempt"])
    jobs = attempt["jobs"]
    required = review["jobs"]
    if (
        attempt["repository"] != review["repository"]
        or attempt["workflow_sha256"] != review["sha256"]
        or attempt["runner_seconds"] is None
        or not re.fullmatch("[0-9a-f]{40}", attempt["revision"])
        or Counter(j["name"] for j in jobs) != Counter(required.keys())
        or not required_wait([attempt], {review["workflow"]}, set(required))["first_pass"]
    ):
        raise ValueError("Need a successful first attempt with all reviewed jobs")
    if earlier is not None and earlier > attempt["wait_seconds"]:
        raise ValueError("Requested seconds exceed the observed wait")
    records = {r["job_id"]: r for r in sample["reports"]}
    expected = {j["id"] for j in jobs if required[j["name"]] is not None}
    if not expected or records.keys() != expected or len(records) != len(sample["reports"]):
        raise ValueError("Need exactly one report per measured job")
    end = datetime.fromisoformat(attempt["finished"])
    created = datetime.fromisoformat(attempt["created"])
    feedback = defaultdict(dict)
    last = set()
    workers = []
    advances = {}
    for job in jobs:
        gap = (end - datetime.fromisoformat(job["finished"])).total_seconds()
        times, tail = {}, 0
        finishes = {}
        if job["id"] in expected:
            report = records[job["id"]]
            times, tail, step = _overlap(job, report, review, attempt["revision"], seen)
            start = (datetime.fromisoformat(step["finished"]) - created).total_seconds()
            start -= step["seconds"]
            if start < 0:
                raise ValueError("Suite step started before workflow creation")
            offsets = report["finished_after_seconds"]
            latest = max(offsets.values())
            for suite, offset in offsets.items():
                finishes[suite] = min(offset, step["seconds"])
                feedback[suite][job["name"]] = start + finishes[suite]
                if gap == 0 and offset == latest:
                    last.add(suite)
        if earlier is not None and earlier > gap:
            advances[job["name"]] = _earlier_job(earlier - gap, finishes)
        workers.append((gap, tail, times))
    return attempt | {"feedback": feedback, "last_suites": last, "advances": advances}, workers


def _wait_target(history, seconds):
    runs = []
    suite_runs = Counter()
    other_work = multiple = 0
    for attempt, _ in history:
        wait = attempt["wait_seconds"] - seconds
        jobs = attempt["advances"]
        runs.append({"run": attempt["run"], "target_wait_s": wait, "jobs": jobs})
        suites = {name for job in jobs.values() for name in job["suites"]}
        suite_runs.update(suites)
        multiple += len(suites) > 1
        other_work += any(job["outside_suites_s"] > 0 for job in jobs.values())
    return {
        "earlier_s": seconds,
        "runs": runs,
        "suite_runs": dict(sorted(suite_runs.items())),
        "multiple_suite_runs": multiple,
        "other_work_runs": other_work,
        "limits": (
            "Assumes fixed job starts and unchanged work outside the timed suites. "
            "A positive outside_suites_s requires other changes too. "
            "Finish times overlap. Do not add the seconds or drop checks."
        ),
    }


def _feedback(history):
    """Compare the first and last result within each run before combining runs."""
    runs = [attempt for attempt, _ in history]
    result = {}
    for suite, jobs in sorted(runs[0]["feedback"].items()):
        reports = [run["feedback"][suite].values() for run in runs]
        result[suite] = {
            "jobs": sorted(jobs),
            "median_first_s": median(map(min, reports)),
            "median_all_s": median(map(max, reports)),
            "last_on_final_job_runs": sum(suite in run["last_suites"] for run in runs),
        }
    return result


def _reductions(workers, path, fraction):
    """The next finisher can become the last one. Recompute the join after each edit."""
    deltas = []
    for gap, tail, times in workers:
        cut = fraction * (times.get(path, 0) if path else sum(times.values()))
        saved = min(tail, cut)
        deltas.append((gap + saved, saved, cut))
    return min(x[0] for x in deltas), sum(x[1] for x in deltas), sum(x[2] for x in deltas)


def _scenario(history, fraction, path=None):
    changes = [_reductions(jobs, path, fraction) for _, jobs in history]
    wait, runner, tests = (round(median(values), 3) for values in zip(*changes))
    return {
        "modelled_wait_reduction_s": wait,
        "modelled_runner_reduction_s": runner,
        "modelled_test_reduction_s": tests,
        "runs_finishing_sooner": sum(gain > 0 for gain, _, _ in changes),
    }


def estimate(review, samples, fraction=0.5, *, earlier=None):
    """Shrink one file at a time on every measured job. Preserve other work and start times."""
    if not samples or not _duration(fraction) or not 0 < fraction < 1:
        raise ValueError("Supply runs and a fraction between zero and one")
    if earlier is not None and (type(earlier) is not int or earlier <= 0):
        raise ValueError("Supply positive whole seconds for the earlier finish")
    _validate_inputs(review)
    seen = set()
    history = [_sample(review, sample, seen, earlier) for sample in samples]
    runs = [a["run"] for a, _ in history]
    if len(set(runs)) != len(runs):
        raise ValueError("Repeated workflow runs")
    groups = [set(times) for _, jobs in history for _, _, times in jobs if times]
    common = set.intersection(*groups)
    rows = [{"path": path, **_scenario(history, fraction, path)} for path in sorted(common)]
    return {
        "runs": runs,
        "runner_inputs": review.get("runner_inputs"),
        "observed_median_wait_s": median(a["wait_seconds"] for a, _ in history),
        "observed_median_runner_s": median(a["runner_seconds"] for a, _ in history),
        "suite_feedback": _feedback(history),
        **({"wait_target": _wait_target(history, earlier)} if earlier is not None else {}),
        "fraction_removed": fraction,
        "excluded_files": sorted(set.union(*groups) - common),
        "whole_suite": _scenario(history, fraction),
        "files": sorted(
            rows, key=lambda r: (-r["modelled_wait_reduction_s"], -r["modelled_runner_reduction_s"])
        ),
        "measured_saving_s": None,
        "assumptions": "Independent jobs with fixed starts, serial tests, other work unchanged. Scenarios overlap and cannot be added. All checks remain required.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument(
        "--github",
        nargs="+",
        type=int,
        metavar="RUN_ID",
        help="Read runs with gh instead of using local samples",
    )
    parser.add_argument(
        "--fraction",
        type=float,
        default=0.5,
        help="Fraction of test time removed in the scenario (default 0.5)",
    )
    parser.add_argument(
        "--earlier", type=int, metavar="SECONDS", help="Show which results must arrive sooner"
    )
    args = parser.parse_args()
    try:
        data = json.loads(args.input.read_bytes())
        review = data["review"]
        samples = (
            [github_sample(review, run) for run in args.github] if args.github else data["samples"]
        )
        result = estimate(review, samples, args.fraction, earlier=args.earlier)
    except (
        KeyError,
        OSError,
        ValueError,
        TypeError,
        subprocess.SubprocessError,
        zipfile.BadZipFile,
    ) as exc:
        parser.error(f"Cannot compare these records. {exc}")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
