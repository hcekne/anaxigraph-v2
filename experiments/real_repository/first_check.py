"""Try a first pytest check on a clean checkout. This experiment never runs the tests."""

from __future__ import annotations

import argparse
import json
import os
from collections import Counter, defaultdict
from collections.abc import Container
from pathlib import Path
from tempfile import TemporaryDirectory

from anaxigraph.analysis.charter import relations
from anaxigraph.analysis.test_selection import _recording_limit
from anaxigraph.application import Application
from anaxigraph.indexing.test_record import FORMAT

from .cochange import capture_history, cochange_advice
from .keyword_search import bm25, toks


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


def _observed(record: dict | None, snapshot, owners: list[str]) -> dict[str, list[str]]:
    """Accept a complete record for exactly the checkout being queried."""
    if record is None:
        return {}
    if (
        record.get("format") != FORMAT
        or not record.get("scope")
        or _recording_limit(record)
        or record.get("revision") != snapshot.revision
        or record.get("files") != snapshot.files
        or record.get("failed") != []
        or record.get("failed_cases") != {}
        or not record.get("tests")
        or not isinstance(record.get("executed"), dict)
    ):
        raise ValueError("Need a verified passing record of this exact checkout")
    observed = defaultdict(list)
    for path in owners:
        executed = set(record["executed"].get(path, []))
        opened = (record.get("reads") or {}).get("opened", {}).get(path, [])
        for index in executed.union(opened):
            if type(index) is not int or not 0 <= index < len(record["tests"]):
                raise ValueError("Invalid observed test index")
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


def _history(root, snapshot, changed, documents, names):
    """Compare prior joint edits with the same three text matches, keeping ties stable."""
    paths = set(changed)
    if not paths <= snapshot.files.keys() or paths.intersection(documents):
        raise ValueError("Choose source paths in this checkout, excluding candidate tests")
    history = capture_history(root, snapshot.revision, paths.union(documents))
    advice = cochange_advice(history, paths, limit=len(documents))
    counts = {row["path"]: row["cochange_commits"] for row in advice["suggestions"]}
    ordered = sorted(names[:3], key=lambda path: -counts.get(path, 0))
    return advice | {
        "suggestions": advice["suggestions"][:3],
        "reranked": [{"path": path, "commits": counts.get(path, 0)} for path in ordered],
    }


def rank(app: Application, task: str, record: dict | None = None, *, changed=()) -> dict:
    brief = app.prepare_change(task)
    graph = app._current()
    if brief["snapshot_id"] != graph.snapshot.id:
        raise ValueError("The map changed while preparing this task")
    owners = [item["path"] for item in brief["likely_owners"]]
    documents = _names(graph)
    names = [path for path, _ in bm25(documents, task)]
    observed = _observed(record, graph.snapshot, owners)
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
        "first_pytest": ["python", "-m", "pytest", "-q", "--", first] if first else None,
        "limits": "A file execution or read does not establish which behavior was checked. Keep full CI and consumer checks.",
    }
    if changed:
        result["history"] = _history(app.root, graph.snapshot, changed, documents, names)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("task")
    parser.add_argument("--record", type=Path)
    parser.add_argument("--changed", nargs="+", help="Known repository-relative source paths")
    args = parser.parse_args()
    os.environ["ANAXIGRAPH_EVIDENCE"] = "off"
    try:
        record = json.loads(args.record.read_text()) if args.record else None
        if args.record and not isinstance(record, dict):
            parser.error("Expected a test record object")
        with TemporaryDirectory() as folder:
            app = Application(args.checkout.resolve(), Path(folder) / "check.sqlite")
            print(json.dumps(rank(app, args.task, record, changed=args.changed), indent=2))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
