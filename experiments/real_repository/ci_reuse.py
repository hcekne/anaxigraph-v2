"""Replay a proposed CI cache key against consecutive pushes. Never authorize skipping a check."""

import argparse
import hashlib
import json
import re
import subprocess
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

from .ci_timing import feedback, required_wait


def _time(text):
    stamp = datetime.fromisoformat(text)
    if stamp.utcoffset() is None:
        raise ValueError("Supply timezone-aware attempt times")
    return stamp


def _tree(root, row):
    revision, workflow = row["revision"], row["workflow"]
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("Expected push records with full revisions")
    if not re.fullmatch(r"\.github/workflows/[\w.-]+\.ya?ml", workflow):
        raise ValueError("Expected a tracked workflow")
    git = ["git", "--no-replace-objects", "-C", str(root)]
    source = subprocess.check_output([*git, "cat-file", "blob", f"{revision}:{workflow}"])
    if row["workflow_sha256"] != hashlib.sha256(source).hexdigest():
        raise ValueError(f"Workflow differs at {revision}")
    entries = subprocess.check_output([*git, "ls-tree", "--full-tree", "-z", revision])
    # A tree entry includes mode, type and ID. Directory IDs cover every nested file.
    tree = {}
    for entry in entries.rstrip(b"\0").split(b"\0"):
        identity, name = entry.split(b"\t", 1)
        tree[name.decode()] = identity
    return tree


def _jobs(row):
    jobs = [(job["name"], tuple(sorted(job["labels"]))) for job in row["jobs"]]
    if (
        not jobs
        or len({name for name, _ in jobs}) != len(jobs)
        or any(not labels for _, labels in jobs)
    ):
        raise ValueError("Supply distinct job names and runner labels")
    return sorted(jobs)


def _block(prior, current, retried, changed, inputs, exclude):
    if prior["workflow_sha256"] != current["workflow_sha256"] or _jobs(prior) != _jobs(current):
        return "workflow_or_jobs"
    relevant = changed & inputs if inputs else changed - exclude
    if relevant:
        return "inputs_changed"
    baseline = required_wait([prior], {prior["workflow"]})
    if prior["run"] in retried or not baseline["first_pass"]:
        return "prior_result"
    seconds = prior["workflow_seconds"]
    if (
        seconds is None
        or seconds < baseline["wait_seconds"]
        or (_time(prior["created"]) + timedelta(seconds=seconds) >= _time(current["created"]))
    ):
        return "not_ready"
    return None


def replay(root, history, *, inputs=(), exclude=()):
    """Ask what a prior pass would have hidden. All timing and outcomes are supplied reports."""
    if len(history) < 2 or (inputs and exclude):
        raise ValueError("Need consecutive push runs and at most one input rule")
    summary = feedback(history)
    first = sorted((a for a in history if a["attempt"] == 1), key=lambda a: _time(a["created"]))
    branch = first[0].get("branch")
    if (
        len(first) < 2
        or not branch
        or any(
            a["event"] != "push"
            or a.get("branch") != branch
            or a.get("head_repository") != a["repository"]
            for a in history
        )
    ):
        raise ValueError("Need at least two push runs from one branch of the same repository")
    if len({_time(r["created"]) for r in first}) != len(first):
        raise ValueError("Ambiguous push order")
    retried = {row["run"] for row in summary["retries"]}
    inputs, exclude = set(inputs), set(exclude)
    prior, tree = first[0], _tree(root, first[0])
    unseen = exclude - tree.keys()
    blocked = Counter()
    matches = []
    for row in first[1:]:
        current = _tree(root, row)
        unseen.difference_update(current)
        if not inputs <= tree.keys() & current.keys() or not (
            tree.keys() - exclude and current.keys() - exclude
        ):
            raise ValueError("Need tracked top-level inputs at both commits")
        changed = {p for p in tree.keys() | current.keys() if tree.get(p) != current.get(p)}
        reason = _block(prior, row, retried, changed, inputs, exclude)
        if reason:
            blocked[reason] += 1
        else:
            matches.append(
                {
                    "prior": prior["run"],
                    "run": row["run"],
                    "revision": row["revision"],
                    "changed": sorted(changed),
                    "outcome": row["outcome"],
                    "runner_seconds": row["runner_seconds"],
                    "wait_seconds": row["wait_seconds"],
                    "first_failed_step": row["first_failed_step"],
                }
            )
        prior, tree = row, current
    if unseen:
        raise ValueError("Unrecognized top-level exclusions: " + ", ".join(sorted(unseen)))
    costs = [row["runner_seconds"] for row in matches]
    return {
        "repository": prior["repository"],
        "branch": branch,
        "workflow": prior["workflow"],
        "inputs": sorted(inputs),
        "exclude": sorted(exclude),
        "runs": len(first),
        "attempts": len(history),
        "blocked": dict(blocked),
        "matches": matches,
        "matched_outcomes": dict(Counter(m["outcome"] or "unfinished" for m in matches)),
        "failures_after_pass": sum(m["outcome"] == "failure" for m in matches),
        "observed_runner_seconds": sum(costs) if None not in costs else None,
        "measured_saving_seconds": None,
        "limits": "Compare supplied first attempts only. Matching paths and job labels cannot establish trust, actual runtime, test selection, external inputs or permission to skip.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    parser.add_argument("history", type=Path, help="JSON attempts from ci_timing")
    rule = parser.add_mutually_exclusive_group()
    rule.add_argument("--inputs", nargs="+", default=[], help="Only these top-level entries")
    rule.add_argument("--exclude", nargs="+", default=[], help="All other top-level entries")
    args = parser.parse_args()
    result = replay(
        args.repo, json.loads(args.history.read_bytes()), inputs=args.inputs, exclude=args.exclude
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
