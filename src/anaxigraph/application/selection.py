"""Test records of this checkout, and the tests it needs according to them."""

from __future__ import annotations

import json
import os
import re
import uuid
from collections import Counter
from pathlib import Path
from typing import Any

from anaxigraph.analysis.test_selection import reach, select_tests
from anaxigraph.contracts import Graph
from anaxigraph.indexing import worktrees
from anaxigraph.indexing.test_record import FORMAT, junit_cases, record_from_coverage
from anaxigraph.indexing.test_run import FORMAT as RUN_FORMAT
from anaxigraph.indexing.test_run import verify

_FOLDER = Path(".anaxigraph-v2") / "test-records"
_SHOWN = 200


def _save(path: Path, value: dict) -> None:
    raw = json.dumps(value, separators=(",", ":")).encode()
    if len(raw) > 10_000_000:
        raise ValueError("Test evidence exceeds its 10 MB per-file budget")
    for folder in (path.parent.parent, path.parent):
        if folder.is_symlink() or path.is_symlink():
            raise ValueError("Test evidence cannot use symlinked storage")
        folder.mkdir(exist_ok=True)
    temporary = path.with_name(uuid.uuid4().hex + ".tmp")
    try:
        with temporary.open("xb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def start_recording(app: Any, suite: str) -> dict:
    _suite_name(suite)
    # Only the finished report needs a graph. Start pytest with the exact input fingerprints.
    with app._scan_lock:
        snapshot = app.indexer.snapshot()
    target = app.root / ".anaxigraph-v2" / "recordings" / f"{suite}.json"
    run_id = uuid.uuid4().hex
    _save(
        target,
        {
            "format": RUN_FORMAT,
            "run_id": run_id,
            "root": str(app.root),
            "revision": snapshot.revision,
            "files": snapshot.files,
        },
    )
    return {
        "manifest": str(target),
        "fresh_python_env": {
            "PYTHONPYCACHEPREFIX": str(target.parent / run_id),
            "PYTHONDONTWRITEBYTECODE": "1",
        },
        "next_step": (
            "Set ANAXIGRAPH_RECORDING to this manifest before running pytest with the reads recorder. "
            "If Python caches may exist, apply fresh_python_env to pytest. "
            "Cached code can hide a same-size edit made within a second."
        ),
    }


def _suite_name(suite: str) -> None:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,39}", suite):
        raise ValueError("A suite name is lowercase letters, digits and hyphens")


def record_tests(
    app: Any,
    coverage: Path,
    suite: str,
    scope: list[str],
    run_root: str = ".",
    recorded_root: str | None = None,
    junit: list[Path] | None = None,
    reads: Path | None = None,
) -> dict[str, Any]:
    """Save a record of one suite's run, taken at the checkout as it is now."""
    _suite_name(suite)
    if not scope or any(not isinstance(item, str) or not item.strip("/") for item in scope):
        raise ValueError("Give at least one folder the suite depends on, such as backend/")
    graph = app._live()
    record = record_from_coverage(
        graph,
        coverage,
        suite=suite,
        scope=scope,
        run_root=run_root,
        recorded_root=recorded_root,
        junit=junit,
        reads=reads,
    )
    if not record["tests"]:
        raise ValueError("The run names no test file of this checkout; check --run-root")
    target = app.root / _FOLDER / f"{suite}.json"
    app._require_live(graph)
    _save(target, record)
    blind = Counter(path.rpartition("/")[0] + "/" for path in record["unmeasured"])
    return reach(record, graph, []) | {
        "loaded_but_not_measured": dict(blind.most_common(10)),
        "next_step": _MEASURE if blind else None,
        "path": str(target),
        "test_files": len(record["tests"]),
        "sources_executed": len(record["executed"]),
        "files_compared": len(record["files"]),
        "ran_at_import": len(record["ran_at_import"]),
        "reads_recorded": record["reads"] is not None,
        "provenance": record["provenance"],
        "bytes": target.stat().st_size,
    }


def _records(app: Any) -> list[dict[str, Any]]:
    """This checkout's records, or those of the worktree that recorded most recently."""
    files = sorted((app.root / _FOLDER).glob("*.json"))
    if not files:
        candidates: list[Path] = []
        for root in worktrees(app.root):
            candidates.extend((root / _FOLDER).glob("*.json"))
        newest = max(candidates, key=os.path.getmtime, default=None)
        files = sorted(newest.parent.glob("*.json")) if newest else []
    records = [json.loads(file.read_text()) for file in files]
    return [record for record in records if record.get("format") == FORMAT]


def observed_tests(app: Any, graph: Any, path: str, limit: int, offset: int) -> list[dict]:
    """File-level runtime observations, distinct from static links and current CI scope."""
    rows = []
    for record in _records(app):
        if path not in record["files"]:
            continue
        executed = set(record["executed"].get(path, []))
        opened = set((record["reads"] or {}).get("opened", {}).get(path, []))
        found = sorted(record["tests"][index] for index in executed | opened)
        seconds = record["seconds"]
        spent = sum(seconds[index] for index in executed | opened)
        rows.append(
            {
                "suite": record["suite"],
                "recorded_revision": record["revision"],
                "provenance": record.get("provenance", {"status": "unverified"}),
                "source_matches": record["files"][path] == graph.snapshot.files.get(path),
                "executing_test_files": len(executed),
                "reading_test_files": len(opened),
                "test_files": found[offset : offset + limit],
                "total": len(found),
                "suite_test_files": len(record["tests"]),
                "recorded_duration_share": round(spent / sum(seconds), 3) if sum(seconds) else None,
                "changed_test_files": sum(
                    record["files"].get(test) != graph.snapshot.files.get(test) for test in found
                ),
                "next_offset": offset + limit if offset + limit < len(found) else None,
                "basis": "Recorded file execution and direct reads; not function coverage, complete consumers or permission to narrow CI.",
            }
        )
    return rows


_MEASURE = "Name those folders with --cov, and with --scope where they lie outside the suite's folders, then record again."
_REACH = (
    "Each estimate considers edits to one file. every_change is the common share of recorded "
    "time. A higher top_level share suggests keeping new names near their users. "
    "current_checkout accounts for all differences since recording. Use tests_for_change "
    "for details and keep required CI checks."
)


def test_reach(app: Any, graph: Graph, paths: list[str]) -> list[dict[str, Any]]:
    """What a change to each of these files would cost in tests, per recorded suite."""
    ci = ci_workflows(app.root)
    rows = [reach(record, graph, paths, ci) for record in _records(app)]
    return [row | {"advice": _REACH} for row in rows if row.get("files")]


def _shadow(
    record: dict[str, Any], picked: dict[str, Any], graph: Any, ran: list[Path], reads: Path | None
) -> dict:
    """Would the selection have caught what a whole-suite run of this checkout caught?"""
    proof = verify(reads, graph, None, ran)
    seconds, failing = junit_cases(ran, record["run_root"], graph.snapshot.files)
    missing = sorted(set(record["tests"]).intersection(graph.snapshot.files) - seconds.keys())
    before = record.get("failed_cases", {})
    new = {path for path, cases in failing.items() if cases - set(before.get(path, []))}
    left_out = new - set(picked["test_files"])
    return {
        "evidence_status": "incomplete"
        if missing
        else "source-bound"
        if proof["status"] == "verified"
        else "unverified",
        "missing_recorded_test_files": missing[:20],
        "failing_test_files": len(failing),
        "failing_when_recorded": sum(
            bool(cases & set(before.get(path, []))) for path, cases in failing.items()
        ),
        "caught": len(new) - len(left_out) if picked["status"] != "all" else None,
        "missed": sorted(left_out) if picked["status"] != "all" else [],
    }


def ci_workflows(root: Path, ref: str | None = None) -> set[str] | None:
    """The workflow file of the GitHub Actions job this is running in, and the local workflows
    it uses; None anywhere else."""
    ref = os.environ.get("GITHUB_WORKFLOW_REF", "") if ref is None else ref
    named = re.search(r"/(\.github/workflows/[^@]+)@", ref)
    found: set[str] = set()
    queue = [named.group(1)] if named else []
    while queue:
        path = queue.pop()
        if path not in found:
            found.add(path)
            try:
                text = (root / path).read_text()
            except (OSError, UnicodeDecodeError):
                continue  # Removed or unreadable: it still counts as changed setup.
            queue += re.findall(r"uses:\s*[\"']?\./(\.github/workflows/[^\s\"'@#]+)", text)
    return found or None


def tests_for_snapshot(
    app: Any,
    graph: Graph,
    full: bool = False,
    ran: list[Path] | None = None,
    reads: Path | None = None,
) -> dict[str, Any]:
    """The test files each recorded suite needs for the caller's captured snapshot.

    `ran` names JUnit reports of a whole-suite run at this checkout; each suite then says
    which failing test files its selection would have left out.
    """
    suites = []
    ci = ci_workflows(app.root)
    for record in _records(app):
        picked = select_tests(record, graph, ci)
        if ran:
            picked["shadow"] = _shadow(record, picked, graph, ran, reads)
        if not full and len(picked["test_files"]) > _SHOWN:
            picked |= {"test_files": picked["test_files"][:_SHOWN], "test_files_truncated": True}
        suites.append(picked)
    if not suites:
        return {
            "status": "no_record",
            "suites": [],
            "next_step": "Run the suite once with one coverage context per test and the reads "
            "recorder, then save it with `anaxigraph record-tests`. Until then every test is "
            "needed.",
        }
    found = {"status": "recorded", "snapshot_id": graph.snapshot.id, "suites": suites}
    return found | {"ci_workflows": sorted(ci)} if ci else found
