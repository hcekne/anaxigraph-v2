"""Time a CI recovery or a whole task through the last required job on one workflow."""

import argparse
import json
import re
import subprocess
from datetime import timedelta
from pathlib import Path

from .ci_reuse import _tree
from .ci_timing import _seconds, _time, feedback, required_wait


def _check_history(root, rows, base):
    feedback(rows)  # One repository and workflow, no missing or duplicated attempts.
    first = rows[0]
    if (base is None and first["outcome"] != "failure") or not first.get("branch"):
        raise ValueError("Start with a failed push on a named branch")
    if any(r["outcome"] == "success" for r in rows[:-1]):
        raise ValueError("Separate work after a successful attempt")
    previous, tree = None, None
    for row in rows:
        if (
            row["event"] != "push"
            or row.get("branch") != first["branch"]
            or row.get("head_repository") != first["repository"]
        ):
            raise ValueError("Use pushes on one branch from the same repository")
        if row["attempt"] == 1:
            current = _tree(root, row)
            if current == tree:
                raise ValueError("A new revision needs a changed tree")
            tree = current
            expected_parent = previous["revision"] if previous else base
            if expected_parent is not None:
                parent = subprocess.check_output(
                    [
                        "git",
                        "--no-replace-objects",
                        "-C",
                        root,
                        "rev-parse",
                        row["revision"] + "^1",
                    ],
                    text=True,
                ).strip()
                if parent != expected_parent:
                    raise ValueError("Need consecutive first-parent revisions")
        elif (
            not previous
            or row["run"] != previous["run"]
            or row["attempt"] != previous["attempt"] + 1
            or not previous["finished"]
            or _time(previous["finished"]) > _time(row["created"])
        ):
            raise ValueError("Need consecutive attempts before the next push")
        previous = row


def _notice(row):
    failed = row["first_failed_step"]
    if failed:
        delay = failed["after_seconds"]
        if (
            type(delay) not in (int, float)
            or delay < 0
            or (row["finished"] and delay > _seconds(row["created"], row["finished"]))
        ):
            raise ValueError("Failed step outside attempt")
        return _time(row["created"]) + timedelta(seconds=delay)
    return _time(row["finished"]) if row["finished"] else None


def _reviews(rows, reviews):
    """A later push is a repair only when a reviewer links it to an earlier failed check."""
    pending = {r["run"]: r for r in rows[1:] if r["attempt"] == 1}
    repairs = 0
    for edit in reviews:
        if type(edit["run"]) is not int or (
            edit["addresses"] is not None and type(edit["addresses"]) is not int
        ):
            raise ValueError("Use numeric run IDs")
        push = pending.pop(edit["run"], None)
        if (
            not push
            or push["revision"] != edit["revision"]
            or not isinstance(edit["reason"], str)
            or not edit["reason"].strip()
        ):
            raise ValueError("Need one reason for an identified later push")
        if edit["addresses"] is None:
            continue
        if not any(
            row["run"] == edit["addresses"]
            and row["outcome"] == "failure"
            and (notice := _notice(row)) is not None
            and notice < _time(push["created"])
            for row in rows
        ):
            raise ValueError("No earlier failure for the claimed repair")
        repairs += 1
    return {"reviewed_repairs": repairs, "unreviewed_pushes": sorted(pending)}


def _elapsed(rows):
    """Count each second of concurrent CI waits once."""
    end = _time(rows[0]["created"])
    gaps = 0.0
    for row in rows:
        start, finish = _time(row["created"]), _time(row["finished"])
        if finish < start:
            raise ValueError("Attempt finished before it started")
        gaps += max(0.0, (start - end).total_seconds())
        end = max(end, finish)
    total = (end - _time(rows[0]["created"])).total_seconds()
    return {"elapsed_seconds": total, "in_ci_seconds": total - gaps, "between_seconds": gaps}


def _complete(row):
    if not row["outcome"] or not row["finished"]:
        return False
    jobs = [j for j in row["jobs"] if j["outcome"] != "skipped" and "carried_from" not in j]
    if not jobs or any(not job["outcome"] or not job.get("finished") for job in jobs):
        return False
    ends = [_time(job["finished"]) for job in jobs]
    return min(ends) >= _time(row["created"]) and max(ends) == _time(row["finished"])


def _task_start(task, rows):
    fields = {"id", "started", "base", "candidate", "repository", "branch", "workflow"}
    if (
        not isinstance(task, dict)
        or task.keys() != fields
        or any(not isinstance(value, str) or not value.strip() for value in task.values())
    ):
        raise ValueError(
            "Supply a task ID, start time, base, candidate, repository, branch and workflow"
        )
    if task["candidate"] != rows[-1]["revision"] or any(
        task[field] != rows[0][field] for field in ("repository", "branch", "workflow")
    ):
        raise ValueError("Task and supplied push history disagree")
    return _seconds(task["started"], rows[0]["created"])


def _failed_step_end(job, moment):
    for step in job["steps"]:
        if step["outcome"] == "failure" and step["seconds"] is not None:
            end = _time(step["finished"])
            # Step times have whole seconds. The log can carry a fractional second.
            if end - timedelta(seconds=step["seconds"]) <= moment < end + timedelta(seconds=1):
                return end
    raise ValueError("Test notice outside a measured failed step")


def _check_case(root, revision, target, command):
    from anaxigraph.indexing.discovery import MAX_INPUT_BYTES

    from .edited_checks import command_for_pytest, example_definitions, unsupported_path

    path, _, name = target.partition("::")
    if (
        unsupported_path(path)
        or ".." in path.split("/")
        or not isinstance(command, list)
        or target not in command[5:]
        or command_for_pytest(command[5:]) != command
    ):
        raise ValueError("First case does not match the suggested tests")
    # Check the recorded source, even if the working tree now holds the repair.
    blob = f"{revision}:{path}"
    git = ["git", "--no-replace-objects", "-C", root, "cat-file"]
    if int(subprocess.check_output([*git, "-s", blob])) > MAX_INPUT_BYTES:
        raise ValueError("Test file exceeds the reader limit")
    definitions = example_definitions(subprocess.check_output([*git, "blob", blob]))
    if not definitions or name not in definitions:
        raise ValueError("Missing or ambiguous example at the failed revision")


def _case_clock(root, rows, reports, task):
    """Time a supplied hint. Never use a log message as proof of an outcome or a repair."""
    pending = {
        (row["run"], row["attempt"], job["id"]): (row, job)
        for row in rows
        for job in row["jobs"]
        if job["outcome"] == "failure"
    }
    earliest = None
    for report in reports:
        key = report["run"], report["attempt"], report["job"]
        if any(type(n) is not int for n in key) or key not in pending:
            raise ValueError("Expected one report per failed job")
        row, job = pending.pop(key)
        if (
            report["status"] != "completed"
            or report["conclusion"] != "failure"
            or report["revision"] != row["revision"]
            or not re.fullmatch("[0-9a-f]{64}", report["log_sha256"])
            or "failed_steps_and_checkout" in report
        ):
            raise ValueError("Need a completed report from the full log at the same revision")
        case, command = report["first_case"], report["cases_pytest"]
        if case is None and command is None:
            continue
        if (
            not case
            or case["kind"] not in {"notice", "summary"}
            or not isinstance(case["target"], str)
        ):
            raise ValueError("Expected an early pytest notice or summary")
        _check_case(root, row["revision"], case["target"], command)
        moment = _time(case["timestamp"])
        end = _failed_step_end(job, moment)
        if earliest is None or moment < _time(earliest["timestamp"]):
            earliest = {
                **{field: report[field] for field in ("run", "attempt", "job", "log_sha256")},
                "kind": case["kind"],
                "timestamp": case["timestamp"],
                "target": case["target"],
                "before_step_end_seconds": max(0.0, (end - moment).total_seconds()),
                "after_first_push_seconds": _seconds(rows[0]["created"], case["timestamp"]),
                "after_task_start_seconds": _seconds(task["started"], case["timestamp"])
                if task
                else None,
            }
    if pending:
        raise ValueError("Missing reports for failed jobs")
    return earliest


def recovery(root, history, required_jobs, reviews=(), *, task=None, pytest_reports=None):
    """Supply every attempt from the recorded base or the first failed push through recovery."""
    if not history or not required_jobs:
        raise ValueError("Supply attempts and required job names")
    rows = sorted(history, key=lambda r: _time(r["created"]))
    if len({_time(row["created"]) for row in rows}) != len(rows):
        raise ValueError("Ambiguous attempt order")
    before_ci = _task_start(task, rows) if task is not None else None
    _check_history(root, rows, task["base"] if task is not None else None)
    pushes = sum(r["attempt"] == 1 for r in rows)
    first, last = rows[0], rows[-1]
    final = [row for row in rows if row["run"] == last["run"]]
    passed = required_wait(final, {last["workflow"]}, set(required_jobs))
    complete = all(_complete(row) for row in rows)
    recovered = (
        complete
        and passed["wait_seconds"] is not None
        and all(_time(r["finished"]) <= _time(last["finished"]) for r in rows)
    )
    notice = _notice(first) if first["first_failed_step"] else None
    costs = [row["runner_seconds"] for row in rows]
    report = {
        "first_run": first["run"],
        "last_run": last["run"],
        "attempts": len(rows),
        "failures": sum(row["outcome"] == "failure" for row in rows),
        "reruns": len(rows) - pushes,
        "later_pushes": pushes - 1,
        **_reviews(rows, reviews),
        "workflow_changed": len({row["workflow_sha256"] for row in rows}) > 1,
        "first_failed_step_seconds": (notice - _time(first["created"])).total_seconds()
        if notice
        else None,
        "observed": _elapsed(rows) if complete else None,
        "runner_seconds": sum(costs) if None not in costs else None,
        "until_pass_seconds": _seconds(first["created"], last["finished"]) if recovered else None,
        "after_failure_seconds": (_time(last["finished"]) - notice).total_seconds()
        if recovered and notice
        else None,
        "limits": "Supplied push history and edit reviews. Gaps can include unrelated work. A passing workflow does not establish developer effort, cause or delivery.",
    }
    if task is not None:
        first_step = min((_notice(row) for row in rows if row["first_failed_step"]), default=None)
        first_pass = False if first["outcome"] == "failure" else None
        report["task"] = task | {
            "before_ci_seconds": before_ci,
            "first_failed_step_seconds": (first_step - _time(task["started"])).total_seconds()
            if first_step
            else None,
            "until_pass_seconds": _seconds(task["started"], last["finished"])
            if recovered
            else None,
            "first_pass": len(rows) == 1 if recovered else first_pass,
            "repair_pushes": None if report["unreviewed_pushes"] else report["reviewed_repairs"],
        }
    if pytest_reports is not None:
        report["first_pytest_case"] = _case_clock(root, rows, pytest_reports, task)
        report["limits"] += (
            " Supplied log times are hints. Checking the test definition does not"
            " authenticate the log or show when a developer saw it."
        )
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    parser.add_argument("history", type=Path, help="One series of attempts from ci_timing")
    parser.add_argument("--required-job", action="append", required=True)
    parser.add_argument("--reviews", type=Path, help="JSON list of reviewed pushes")
    parser.add_argument("--task", type=Path, help="Task identity, source revisions and start time")
    parser.add_argument(
        "--pytest-report",
        type=Path,
        action="append",
        help="One failed_checks report per failed job",
    )
    args = parser.parse_args()
    try:
        history = json.loads(args.history.read_bytes())
        reviews = json.loads(args.reviews.read_bytes()) if args.reviews else []
        task = json.loads(args.task.read_bytes()) if args.task else None
        if args.task and task is None:
            raise ValueError("Missing task details")
        reports = (
            [json.loads(path.read_bytes()) for path in args.pytest_report]
            if args.pytest_report
            else None
        )
        report = recovery(
            args.repo, history, args.required_job, reviews, task=task, pytest_reports=reports
        )
    except (OSError, KeyError, TypeError, ValueError, subprocess.CalledProcessError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
