"""Reviewable GitHub Actions trial. No checkout writes or execution of project commands."""

from __future__ import annotations

import argparse
import json
import re
from copy import deepcopy
from difflib import unified_diff
from pathlib import Path

import yaml

from anaxigraph.indexing.ci_evidence import MAX_BYTES, capture_ci_evidence
from anaxigraph.indexing.discovery import capture_sources

from .ci_timing import opportunity


def _read(root: Path, review: dict) -> tuple[str, dict]:
    path = review["workflow"]
    if not re.fullmatch(r"\.github/workflows/[\w.-]+\.ya?ml", path):
        raise ValueError("Expected a workflow path")
    identities = {path: review["sha256"]}
    source = capture_sources(root, [path], identities, maximum=MAX_BYTES)[path]
    captured = capture_ci_evidence(root, identities)["pipelines"][0]
    if captured["status"] != "parsed" or captured["jobs_truncated"]:
        raise ValueError("Incomplete workflow declaration")
    if not source.endswith("\n") or "\r" in source:
        raise ValueError("Expected a newline-terminated workflow using LF")
    if re.search(r"\b(secrets|needs|inputs|steps)\s*[.\[]", source, re.IGNORECASE):
        raise ValueError("A dynamic dependency requires separate review")
    return source, captured


def _matrix(job: dict, check: dict) -> tuple[str, dict]:
    if "strategy" not in job:
        if "if" in check:
            raise ValueError("Conditional check needs separate review")
        return job["name"], {}
    match = re.fullmatch(r"matrix\.(\w+) == '([\w.-]+)'", check.get("if", ""))
    if not match:
        raise ValueError("Expected a check for exactly one matrix value")
    axis, value = match.groups()
    matrix = job["strategy"]["matrix"]
    variable = "${{ matrix." + axis + " }}"
    if (
        set(job["strategy"]) != {"matrix"}
        or set(matrix) != {axis}
        or not isinstance(matrix[axis], list)
        or matrix[axis].count(value) != 1
        or variable not in job["name"]
    ):
        raise ValueError("Cannot isolate this matrix entry")
    return job["name"].replace(variable, value), {"strategy": {"matrix": {axis: [value]}}}


def _timed(source: str, boundaries: dict) -> str:
    """Put the same step boundaries in both arms, preserving command order."""
    for command, name in boundaries.items():
        marker = f"          {command}\n"
        if (
            len(command.splitlines()) != 1
            or source.count(marker) != 1
            or not re.fullmatch(r"[\w ,()-]+", name)
        ):
            raise ValueError("Timing boundary is ambiguous")
        source = source.replace(marker, f"      - name: {name}\n        run: |\n" + marker)
    return source


def _reviewed_job(workflow: dict, review: dict, declaration: dict) -> dict:
    if (
        not review["independence"].strip()
        or set(workflow) - {"name", "on", "permissions", "jobs"}
        or workflow.get("permissions") != {"contents": "read"}
        or list(workflow["jobs"]) != [review["job"]]
        or not re.fullmatch("[a-zA-Z_][a-zA-Z0-9_-]*", review["new_job"])
        or review["new_job"] == review["job"]
        or not re.fullmatch(r"[\w .()-]+", review["name"])
    ):
        raise ValueError("Need one reviewed job with read-only permissions")
    job = workflow["jobs"][review["job"]]
    if (
        set(job) - {"name", "runs-on", "strategy", "steps"}
        or declaration["steps_truncated"]
        or job["runs-on"] != "ubuntu-latest"
        or any("continue-on-error" in step or "id" in step for step in job["steps"])
        or any("download-artifact@" in step.get("uses", "") for step in job["steps"])
    ):
        raise ValueError("Unsupported dependencies, runner or job behavior")
    return job


def _locate(job: dict, review: dict) -> tuple[int, str, dict]:
    steps = job["steps"]
    positions = [i for i, step in enumerate(steps) if step.get("name") == review["move"]]
    setup = review["setup_steps"]
    if len(positions) != 1 or not 0 < setup < positions[0] < len(steps) - 1:
        raise ValueError("Need setup, retained work and a unique check with its report")
    index = positions[0]
    check, upload = steps[index : index + 2]
    observed_name, strategy = _matrix(job, check)
    always = "always()" + (" && " + check["if"] if "if" in check else "")
    if any(
        "uses" in step
        and not re.fullmatch(r"actions/(checkout|setup-[\w-]+)@[\w.-]+", step["uses"])
        for step in steps[:setup]
    ):
        raise ValueError("Unknown setup action would be duplicated")
    if (
        set(check) - {"name", "run", "if"}
        or not check.get("run")
        or any(
            word in check["run"].replace("${RUNNER_TEMP}", "")
            for word in ("$", "GITHUB_", "eval ", "`")
        )
        or set(upload) - {"name", "if", "uses", "with"}
        or not upload.get("uses", "").startswith("actions/upload-artifact@")
        or upload.get("if") != always
        or upload["with"].get("if-no-files-found") not in {"error", "warn"}
        or not upload["with"].get("path")
        or any("if" in step or "upload-artifact@" in step.get("uses", "") for step in steps[:setup])
    ):
        raise ValueError("Need an independent static check and unconditional evidence upload")
    return index, observed_name, strategy


def _verify_control(workflow: dict, control: str, review: dict, index: int) -> dict:
    """Rejoin the timed commands, then compare the entire declaration."""
    parsed = yaml.load(control, Loader=yaml.BaseLoader)
    original = deepcopy(parsed)
    steps = original["jobs"][review["job"]]["steps"]
    for command, name in reversed(list(review.get("timing_boundaries", {}).items())):
        [i] = [i for i, step in enumerate(steps) if step.get("name") == name]
        if (
            i <= review["setup_steps"]
            or set(steps[i - 1]) != {"name", "run"}
            or set(steps[i]) != {"name", "run"}
            or not steps[i]["run"].startswith(command + "\n")
        ):
            raise ValueError("Only split reviewed commands from an unconditional shell step")
        steps[i - 1]["run"] += steps.pop(i)["run"]
    expected = deepcopy(workflow)
    expected["jobs"][review["job"]]["steps"][index + 1]["with"]["if-no-files-found"] = "error"
    if original != expected:
        raise ValueError("Instrumentation changed workflow behavior")
    return parsed


def schedules(root: Path, review: dict) -> dict:
    """Split a reviewed standalone check and its always-upload step into a sibling job."""
    source, captured = _read(root, review)
    workflow = yaml.load(source, Loader=yaml.BaseLoader)
    [declaration] = captured["jobs"]
    job = _reviewed_job(workflow, review, declaration)
    index, observed_name, strategy = _locate(job, review)
    setup = review["setup_steps"]

    lines = source.splitlines(keepends=True)
    offsets = [step["line"] - 1 for step in declaration["steps"]] + [len(lines)]
    start, end = offsets[index], offsets[index + 2]
    prefix = "".join(lines[offsets[0] : offsets[setup]])
    moved = "".join(lines[start:end]).replace("if-no-files-found: warn", "if-no-files-found: error")
    before = "".join(lines[:start])
    after = "".join(lines[end:])
    timed = _timed(before, review.get("timing_boundaries", {}))
    control = timed + moved + after
    target = {"name": review["name"], "runs-on": job["runs-on"], **strategy}
    # Keep matrix expressions intact by reusing a one-value matrix for the new job.
    header = yaml.safe_dump({review["new_job"]: target}, sort_keys=False)
    header = "".join("  " + line for line in header.splitlines(keepends=True))
    candidate = timed + after + "\n" + header + "    steps:\n" + prefix + moved
    expected = _verify_control(workflow, control, review, index)
    kept = expected["jobs"][review["job"]]["steps"]
    position = next(i for i, step in enumerate(kept) if step.get("name") == review["move"])
    pair = kept[position : position + 2]
    del kept[position : position + 2]
    expected["jobs"][review["new_job"]] = target | {"steps": job["steps"][:setup] + pair}
    if yaml.load(candidate, Loader=yaml.BaseLoader) != expected:
        raise ValueError("Candidate changed other workflow behavior")
    return {
        "source": source,
        "control": control,
        "candidate": candidate,
        "observed_job": observed_name,
    }


def patch(path: str, source: str, candidate: str) -> str:
    return "".join(
        unified_diff(source.splitlines(True), candidate.splitlines(True), "a/" + path, "b/" + path)
    )


def propose(root: Path, review: dict, history: list[dict]) -> dict:
    """Only emit a patch for a reviewed check that could shorten the median wait."""
    try:
        trial = schedules(root, review)
        timing = opportunity(history, review, trial["observed_job"])
    except (KeyError, ValueError, TypeError, AttributeError, yaml.YAMLError) as exc:
        return {"status": "unknown", "reason": str(exc)}
    if not timing["median_overlap_ceiling_seconds"]:
        return {"status": "keep", "timing": timing}
    return {
        "status": "proposed",
        "workflow": review["workflow"],
        "reviewed_sha256": review["sha256"],
        "timing": timing,
        "move": review["move"],
        "runs": [
            {"id": a["run"], "revision": a["revision"], "attempt": a["attempt"]} for a in history
        ],
        "reason": review["independence"],
        "limits": "Applies to this workflow only. Branch rules, other required workflows and shell dependencies need review.",
        "preserve": "Keep every original command and matrix entry. Require the new job and report too.",
        "verify": "Check setup, permissions, consumers and branch rules. Run matched controls and a failure trial.",
        "rollback": "Reverse the reviewed patch with git apply -R in the trial checkout.",
        "patch": patch(review["workflow"], trial["source"], trial["candidate"]),
        "control_patch": patch(review["workflow"], trial["source"], trial["control"]),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("review", type=Path)
    parser.add_argument("history", type=Path)
    args = parser.parse_args()
    print(
        json.dumps(
            propose(
                args.checkout.resolve(),
                json.loads(args.review.read_text()),
                json.loads(args.history.read_text()),
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
