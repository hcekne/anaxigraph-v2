"""Try a first pytest check on a clean checkout. This experiment never runs the tests."""

from __future__ import annotations

import argparse
import json
import os
import re
from collections import Counter, defaultdict
from collections.abc import Container
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory

from anaxigraph.analysis.charter import relations
from anaxigraph.analysis.guidance import _pytest_example
from anaxigraph.analysis.test_selection import recording_limit
from anaxigraph.application import Application
from anaxigraph.indexing.test_record import FORMAT
from anaxigraph.storage import read_parts

from .ci_test_cost import file_times
from .cochange import capture_history, cochange_advice
from .edited_checks import command_for_pytest, function_edits, unsupported_path
from .keyword_search import bm25, toks
from .local_checks import caller_types


def _names(graph) -> dict[str, Counter]:
    """A test-like filename alone can also be a production module."""
    documents: dict[str, Counter] = {}
    for node in graph.nodes:
        if (
            node.kind == "function"
            and node.name.startswith("test_")
            and Path(node.path).match("test_*.py")
        ):
            owner = node.data["qualified_name"].rpartition(".")[0]
            if owner and not owner.startswith("Test"):
                continue
            if node.path not in documents:
                documents[node.path] = Counter(toks(node.path))
            documents[node.path].update(toks(node.name))
    return documents


def _timings(record, snapshot):
    """Accept a complete passing recording of this checkout."""
    scope = record.get("scope")
    provenance = record.get("provenance")
    if (
        record.get("format") != FORMAT
        or not scope
        or not isinstance(scope, list)
        or not all(isinstance(p, str) for p in scope)
        or not isinstance(provenance, dict)
        or not isinstance(provenance.get("run_id"), str)
        or not provenance["run_id"]
        or not isinstance(record.get("suite"), str)
        or not record["suite"]
        or recording_limit(record)
        or record.get("revision") != snapshot.revision
        or record.get("files") != snapshot.files
        or record.get("failed") != []
        or record.get("failed_cases") != {}
        or not isinstance(record.get("executed"), dict)
        or not isinstance(record.get("reads"), dict)
        or not isinstance(record["reads"].get("opened"), dict)
    ):
        raise ValueError("Need a verified passing record of this exact checkout")
    times = file_times(record)
    cases = record["cases"]
    if (
        not isinstance(cases, dict)
        or cases.keys() != times.keys()
        or any(not ids or not isinstance(ids, list) for ids in cases.values())
        or any(
            not isinstance(case, str) or not re.fullmatch(r"[0-9a-f]{64}", case)
            for ids in cases.values()
            for case in ids
        )
    ):
        raise ValueError("Need recorded test cases for every timed file")
    return times


def _observed(record, owners):
    observed = defaultdict(list)
    for path in owners:
        executed = record["executed"].get(path, [])
        opened = record["reads"]["opened"].get(path, [])
        if not isinstance(executed, list) or not isinstance(opened, list):
            raise ValueError("Invalid observation lists")
        if any(type(i) is not int or not 0 <= i < len(record["tests"]) for i in executed + opened):
            raise ValueError("Invalid observed test index")
        for index in set(executed).union(opened):
            observed[record["tests"][index]].append(path)
    return observed


def _combined(names: list[str], evidence: Container[str]) -> list[str]:
    """Promote one text match with evidence, preserving search order for the rest."""
    linked = [path for path in names if path in evidence]
    return list(dict.fromkeys(linked[:1] + names))[:3]


def _linked(graph, owners, names):
    """Try resolved direct references. Keep them separate from runtime observations."""
    _, links = relations(graph)
    consumers = [links[path]["consumers"] for path in owners]
    return {
        "linked_first": _combined(names, set().union(*consumers[:1])),
        "linked_any": _combined(names, set().union(*consumers)),
    }


def _call_example(graph, path, sources):
    """Show the first resolved call from a test in the file already suggested."""
    tests = {
        node.id: node.data["qualified_name"]
        for node in graph.nodes
        if node.path == path and _pytest_example(node)
    }
    functions = {
        node.id
        for node in graph.nodes
        if node.kind == "function" and node.path in sources and node.path.endswith(".py")
    }
    calls = [
        (edge.line, edge.target, tests[edge.source])
        for edge in graph.edges
        if edge.path == path
        and edge.kind == "calls"
        and edge.resolution == "resolved"
        and edge.source in tests
        and edge.target in functions
    ]
    if not calls:
        return None
    line, target, case = min(calls)
    return {
        "path": path,
        "call_line": line,
        "target": target,
        "test_count": len({name for _, _, name in calls}),
        "pytest": command_for_pytest([path + "::" + case.replace(".", "::")]),
        "advice": "Inspect this call. Other cases in the file can catch different failures.",
    }


def _observed_plan(record, times, paths, names):
    """Preserve name order among observed files. Keep the static comparison separate."""
    observed = _observed(record, sorted(set(paths)))
    folder = record.get("run_root")
    if not isinstance(folder, str) or not folder or "\\" in folder:
        raise ValueError("Invalid recorded working directory")
    root = PurePosixPath(folder)
    if root.is_absolute() or ".." in root.parts:
        raise ValueError("Expected a working directory inside the checkout")
    matches = []
    for path in [p for p in names if p in observed and not unsupported_path(p)][:3]:
        relative = PurePosixPath(path).relative_to(root).as_posix()
        if unsupported_path(relative):
            raise ValueError("Unsupported path inside the recorded working directory")
        matches.append(
            {
                "path": path,
                "sources": observed[path],
                "recorded_seconds": times[path],
                "pytest": command_for_pytest([relative]),
            }
        )
    return {
        "suite": record["suite"],
        "run_id": record["provenance"]["run_id"],
        "run_root": root.as_posix(),
        "matches": matches,
        "limits": "Run these commands from run_root. Recorded file time excludes startup. Execution or a direct read does not prove fault detection. Keep full CI and consumer checks.",
    }


def planned_check(graph, paths, names):
    """Start from known source modules. Never treat proposed test paths as evidence."""
    modules, links = relations(graph)
    sources = {p for p in paths if p in modules and not modules[p].data.get("is_test")}
    consumers = set().union(*(links[p]["consumers"] for p in sources))
    ranked = _combined([p for p in names if not unsupported_path(p)], consumers)
    direct = links[ranked[0]]["dependencies"] & sources if ranked else set()
    return {
        "ranked": ranked,
        "basis": "direct_reference" if direct else "names_only" if ranked else "no_match",
        "direct_sources": sorted(direct),
        "first_pytest": command_for_pytest(ranked[:1]),
        "call_example": _call_example(graph, ranked[0], direct) if direct else None,
    }


def _matches(graph, task, changed, record):
    documents = _names(graph)
    paths = set(changed or ())
    if not paths <= graph.snapshot.files.keys() or paths.intersection(documents):
        raise ValueError("Choose source paths in this checkout, excluding candidate tests")
    names = [path for path, _ in bm25(documents, task)]
    plan = planned_check(graph, paths, names) if paths else None
    if record is not None:
        times = _timings(record, graph.snapshot)
        if plan is not None:
            plan["observed"] = _observed_plan(record, times, paths, names)
    return documents, names, plan


def _plan_from(app, database, task, changed, record=None):
    """Reuse structural facts only. Recheck the files without saving the result."""
    if not task.strip() or len(task) > 4000:
        raise ValueError("task must be nonempty text of at most 4,000 characters")
    parts = read_parts(database, app.root, app.store.max_bytes)
    if not parts:
        raise ValueError("Expected a readable AnaxiGraph map of this checkout")
    app.indexer.seed(lambda: parts)
    graph = app.indexer.scan()
    _, _, plan = _matches(graph, task, changed, record)
    return {
        "revision": graph.snapshot.revision,
        "snapshot_id": graph.snapshot.id,
        "task": task,
        "indexing": app.indexer.last_scan,
        "planned": plan,
        "limits": "Suggestions only. Keep full CI and consumer checks.",
    }


def _history(root, snapshot, changed, documents, names):
    """Compare prior joint edits with the same three text matches, keeping ties stable."""
    paths = set(changed)
    history = capture_history(root, snapshot.revision, paths.union(documents))
    advice = cochange_advice(history, paths, limit=len(documents))
    counts = {row["path"]: row["cochange_commits"] for row in advice["suggestions"]}
    ordered = sorted(names[:3], key=lambda path: -counts.get(path, 0))
    return advice | {
        "suggestions": advice["suggestions"][:3],
        "reranked": [{"path": path, "commits": counts.get(path, 0)} for path in ordered],
    }


def _caller_checks(graph, symbols, documents):
    """One call site per external caller and function. A matching name is only a clue."""
    targets = {
        n.id: n.path
        for n in graph.nodes
        if n.kind == "function" and n.path.endswith(".py") and n.id in symbols
    }
    if targets.keys() != symbols:
        raise ValueError("Choose Python function IDs from this checkout")
    _, links = relations(graph)
    eligible = {p for p in documents if not unsupported_path(p)}
    calls = {}
    for edge in graph.edges:
        if edge.target not in targets or edge.path == targets[edge.target]:
            continue
        if edge.kind == "calls" and edge.resolution == "resolved":
            key = (edge.target, edge.path)
            calls[key] = min(calls.get(key, edge.line), edge.line)
    direct, linked, hints = {}, {}, {}
    callers = []
    for (symbol, path), line in sorted(calls.items()):
        tests = {path} if path in eligible else links[path]["tests"] & eligible
        for test in tests:
            (direct if path in eligible else linked).setdefault(test, len(callers))
        row = dict(symbol=symbol, path=path, line=line, linked=sorted(tests)[:3], total=len(tests))
        sibling = Path(path).with_name("test_" + Path(path).name).as_posix()
        if not tests and sibling in eligible:
            row["name_hint"] = sibling
            hints.setdefault(sibling, len(callers))
        callers.append(row)
    witnesses = hints | linked | direct
    files = list(dict.fromkeys(sorted(direct) + sorted(linked) + sorted(hints)))
    # Include a reason for each suggested file even when many callers have no tests.
    required = {witnesses[path] for path in files[:3]}
    sites = {row["path"]: i for i, row in enumerate(callers)}
    mypy = caller_types(graph.snapshot, sites.keys())
    required.update(sites[path] for path in mypy.get("additional", []))
    visible = sorted(range(len(callers)), key=lambda i: i not in required)[:20]
    missing = sorted(symbols - {symbol for symbol, _ in calls})
    return {
        "callers": [callers[i] for i in sorted(visible)],
        "total": len(callers),
        "without_caller": missing[:20],
        "without_caller_count": len(missing),
        "without_test_link": sum(not row["linked"] for row in callers),
        "eligible_files": len(files),
        "files_pytest": command_for_pytest(files[:3]),
        "mypy": mypy,
        "limits": (
            "Resolved calls from other files only. A test may exercise different behavior. "
            "Filename hints have no observed link. Inspect missing callers and keep full CI."
        ),
    }


def rank(
    app: Application, task: str, record: dict | None = None, *, changed=(), symbols=(), before=None
) -> dict:
    brief = app.prepare_change(task)
    graph = app._current()
    if brief["snapshot_id"] != graph.snapshot.id:
        raise ValueError("The map changed while preparing this task")
    owners = [item["path"] for item in brief["likely_owners"]]
    documents, names, plan = _matches(graph, task, changed, record)
    observed = _observed(record, owners) if record is not None else {}
    combined = _combined(names, observed)
    first = combined[0] if combined else None
    result = {
        "revision": graph.snapshot.revision,
        "task": task,
        "owners": owners,
        "brief": brief["tests"][:3],
        "names": names[:3],
        **_linked(graph, owners, names),
        "combined": combined,
        "observed_owners_for_first": observed.get(first, []),
        "first_pytest": command_for_pytest(combined[:1]),
        "limits": "A file execution or read does not establish which behavior was checked. Keep full CI and consumer checks.",
    }
    if changed:
        result["history"] = _history(app.root, graph.snapshot, changed, documents, names)
        result["planned"] = plan
    selected = set(symbols or ())
    if before is not None:
        edits = function_edits(
            before,
            graph,
            app.indexer.captured_sources(graph.snapshot),
            excluded=app.indexer.excluded,
        )
        selected.update(edits["changed"] + edits["added"])
        for key in ("changed", "added", "removed", "review"):
            items = edits[key]
            edits[key + "_count"] = len(items)
            edits[key] = dict(list(items.items())[:20]) if key == "review" else items[:20]
        result["function_edits"] = edits
    if selected or before is not None:
        result["caller_checks"] = _caller_checks(graph, selected, documents)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("task")
    parser.add_argument("--record", type=Path)
    parser.add_argument("--changed", nargs="+", help="Known repository-relative source paths")
    parser.add_argument(
        "--plan-from", type=Path, help="Show only the planned check using a trusted local map"
    )
    parser.add_argument("--symbol", action="append", help="Look for calls to this function ID")
    parser.add_argument("--before", type=Path, help="Compare functions with this earlier checkout")
    args = parser.parse_args()
    if args.plan_from and (not args.changed or args.symbol or args.before):
        parser.error("--plan-from requires --changed and excludes --symbol and --before")
    os.environ["ANAXIGRAPH_EVIDENCE"] = "off"
    try:
        record = json.loads(args.record.read_text()) if args.record else None
        if args.record and not isinstance(record, dict):
            parser.error("Expected a test record object")
        with TemporaryDirectory() as folder:
            app = Application(args.checkout.resolve(), Path(folder) / "check.sqlite")
            if args.plan_from:
                result = _plan_from(app, args.plan_from, args.task, args.changed, record)
            else:
                result = rank(
                    app,
                    args.task,
                    record,
                    changed=args.changed,
                    symbols=args.symbol,
                    before=args.before,
                )
            print(json.dumps(result, indent=2))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
