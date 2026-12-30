"""Verify the source state and completed outputs of one recorded pytest invocation."""

from __future__ import annotations

import hashlib
from pathlib import Path

from anaxigraph.contracts import Graph

FORMAT = "anaxigraph-test-run-v1"


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _verify_sources(recorded: object, current: dict[str, str]) -> None:
    if not isinstance(recorded, dict):
        raise ValueError("Invalid recording manifest")
    if recorded == current:
        return
    changed = [
        path
        for path in recorded.keys() | current.keys()
        if path not in recorded or path not in current or recorded[path] != current[path]
    ]
    path = min(changed)
    kind = "added" if path not in recorded else "removed" if path not in current else "modified"
    raise ValueError(
        f"Recording source differs from this checkout. First of {len(changed)} "
        f"({kind}) {ascii(path)[:180]}. Preserve the original record"
    )


def _verify_artifacts(artifacts: dict, coverage: Path | None, junit: list[Path]) -> None:
    if coverage is not None and artifacts.get("coverage") != digest(coverage):
        raise ValueError("Coverage does not belong to this completed recording")
    if len(junit) != 1 or artifacts.get("junit") != digest(junit[0]):
        raise ValueError("JUnit does not belong to this completed recording")


def verify(reports: list[dict], graph: Graph, coverage: Path | None, junit: list[Path]) -> dict:
    if not reports:
        return {"status": "unverified", "reason": "No source-bound reads recording"}
    found = reports[0]
    run = found.get("recording")
    if run is None:
        return {"status": "unverified", "reason": "Legacy recording has no source/run binding"}
    if not isinstance(run, dict) or run.get("format") != FORMAT or not run.get("run_id"):
        raise ValueError("Invalid recording manifest")
    _verify_sources(run.get("files"), graph.snapshot.files)
    if not found.get("complete") or found.get("run_id") != run["run_id"]:
        raise ValueError("Recording did not complete against its original source")
    _verify_artifacts(found.get("artifacts", {}), coverage, junit)
    filtered = any(part.get("filtered") for part in reports)
    if filtered and coverage is not None:
        raise ValueError("pytest filtered tests. Run the full suite before replacing its record")
    return {
        "status": "verified",
        "unfiltered": all(part.get("filtered") is False for part in reports),
        "run_id": run["run_id"],
        "environment": found["environment"],
        "observations": found.get("format"),
    }
