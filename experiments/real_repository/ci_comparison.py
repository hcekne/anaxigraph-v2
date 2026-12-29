"""Compare matched workflow schedules. Failed or incomplete pairs stay in the report."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from datetime import datetime
from pathlib import Path
from statistics import median

ARMS = ("control", "candidate")


def _consistent(row: dict, jobs: list[dict]) -> bool:
    """Reject a claimed saving when the underlying job clocks disagree."""
    try:
        start = datetime.fromisoformat(row["created"])
        ends = {j["name"]: datetime.fromisoformat(j["finished"]) for j in jobs}
        end = max(ends.values())
        return (
            start.tzinfo is not None
            and end > start
            and end == datetime.fromisoformat(row["finished"])
            and sorted(row["last"]) == sorted(k for k, v in ends.items() if v == end)
            and (end - start).total_seconds() == row["wait_seconds"]
            and all(0 < j["seconds"] <= (ends[j["name"]] - start).total_seconds() for j in jobs)
            and sum(j["seconds"] for j in jobs) == row["runner_seconds"]
        )
    except (KeyError, TypeError, ValueError):
        return False


def _issues(row: dict, expected: dict, study: dict) -> list[str]:
    """Compare measured jobs with the predeclared obligations of this schedule."""
    issues = []
    for field in ("repository", "workflow", "event"):
        if row.get(field) != study[field]:
            issues.append(f"wrong {field}")
    for field in ("revision", "workflow_sha256"):
        if not expected[field] or row.get(field) != expected[field]:
            issues.append(f"wrong {field}")
    if row.get("outcome") != "success":
        issues.append(row.get("outcome") or "unfinished")
    if row.get("attempt") != 1:
        issues.append("retry or unknown attempt")
    jobs = row.get("jobs", [])
    if Counter(j["name"] for j in jobs) != Counter(expected["jobs"].keys()) or not jobs:
        issues.append("missing, extra or repeated job")
    for job in jobs:
        if job["outcome"] != "success" or job["labels"] != study["runner"]:
            issues.append(f"unexpected result or runner for {job['name']}")
        if any(s["outcome"] not in {"success", "skipped"} for s in job["steps"]):
            issues.append(f"unsuccessful step in {job['name']}")
        for step in expected["jobs"].get(job["name"], []):
            outcomes = [s["outcome"] for s in job["steps"] if s["name"] == step]
            if outcomes != ["success"]:
                issues.append(f"{job['name']} needs one successful {step}")
    if not _consistent(row, jobs):
        issues.append("missing or inconsistent timing")
    if not study["artifacts"] or sorted(row.get("verified_artifacts", [])) != sorted(
        study["artifacts"]
    ):
        issues.append("missing or unexpected artifact evidence")
    if not study["inputs"] or row.get("inputs") != study["inputs"]:
        issues.append("unmatched source, toolchain or cache conditions")
    return issues


def compare(study: dict, history: list[dict]) -> dict:
    """Pair by predeclared run IDs. Never replace an unsuccessful pair with a later success."""
    arms = study["schedules"]
    if any(arms["control"][k] == arms["candidate"][k] for k in ("workflow_sha256", "revision")):
        raise ValueError("Expected two different workflow revisions")
    if study["minimum_pairs"] < 1 or study["target_seconds"] < 0:
        raise ValueError("Need a positive sample size and nonnegative target")
    for arm in ARMS:
        required = arms[arm]["jobs"]
        if not required or any(
            not steps or len(steps) != len(set(steps)) for steps in required.values()
        ):
            raise ValueError("List the distinct required steps for each job")
    pairs = study["pairs"]
    counts = Counter(pair.get(arm) for pair in pairs for arm in ARMS)
    records = {row["run"]: row for row in history}
    if records.keys() - counts.keys():
        raise ValueError("Unpaired runs in the supplied history")
    attempts = Counter(row["run"] for row in history)
    results = []
    differences = []
    costs = {arm: [] for arm in ARMS}
    waits = {arm: [] for arm in ARMS}
    for index, pair in enumerate(pairs):
        issues = []
        for arm in ARMS:
            identity = pair.get(arm)
            row = records.get(identity)
            if not row or not identity or counts[identity] != 1:
                issues.append(f"{arm} run missing or repeated")
            elif attempts[identity] != 1:
                states = [f"{r['attempt']} {r['outcome']}" for r in history if r["run"] == identity]
                issues.append(f"{arm} multiple attempts " + ", ".join(states))
            else:
                issues.extend(f"{arm} {why}" for why in _issues(row, arms[arm], study))
        result = {"runs": pair}
        results.append(result)
        if not issues:
            first, second = ARMS if index % 2 == 0 else ARMS[::-1]
            a, b = (records[pair[arm]] for arm in (first, second))
            if datetime.fromisoformat(a["created"]) >= datetime.fromisoformat(b["created"]):
                issues.append("wrong or unknown dispatch order")
        if issues:
            result["excluded"] = issues
            result["attempts"] = [
                {key: row.get(key) for key in ("run", "attempt", "outcome", "runner_seconds")}
                for row in history
                if row["run"] in pair.values()
            ]
            continue
        for arm in ARMS:
            row = records[pair[arm]]
            waits[arm].append(row["wait_seconds"])
            costs[arm].append(row["runner_seconds"])
            result[arm] = {k: row[k] for k in ("wait_seconds", "runner_seconds", "last")}
        delta = waits["control"][-1] - waits["candidate"][-1]
        differences.append(delta)
        result["seconds_saved"] = delta
    report = {
        "pairs": results,
        "complete": len(differences),
        "excluded": len(results) - len(differences),
        "decision": "insufficient evidence",
    }
    if not differences:
        return report
    gain = median(differences)
    for arm in ARMS:
        report[arm] = {
            "median_seconds": median(waits[arm]),
            "slowest_seconds": max(waits[arm]),
            "runner_minutes": round(sum(costs[arm]) / 60, 2),
        }
    report.update(
        median_seconds_saved=gain,
        range_seconds_saved=[min(differences), max(differences)],
        wins=sum(d > 0 for d in differences),
        ties=differences.count(0),
        losses=sum(d < 0 for d in differences),
    )
    if len(differences) == len(results) >= study["minimum_pairs"]:
        report["decision"] = (
            "review cost and failure controls"
            if gain > 0 and gain >= study["target_seconds"]
            else "keep original schedule"
        )
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("study", type=Path)
    parser.add_argument("history", type=Path)
    args = parser.parse_args()
    study = json.loads(args.study.read_text())
    rows = json.loads(args.history.read_text())
    print(json.dumps(compare(study, rows), indent=2))


if __name__ == "__main__":
    main()
