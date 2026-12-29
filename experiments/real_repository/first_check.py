"""Try a first pytest check on a clean checkout. This experiment never runs the tests."""

from __future__ import annotations

import argparse
import json
import os
from collections import Counter, defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory

from anaxigraph.analysis.test_selection import _recording_limit
from anaxigraph.application import Application
from anaxigraph.indexing.test_record import FORMAT

from .keyword_search import bm25, toks


def _names(graph) -> dict[str, Counter]:
    """Index paths and test function names. Never include a test's implementation."""
    documents = {
        n.path: Counter(toks(n.path))
        for n in graph.nodes
        if n.kind == "module" and Path(n.path).match("test_*.py")
    }
    for node in graph.nodes:
        if node.path in documents and node.kind == "function" and node.name.startswith("test_"):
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


def _combined(names: list[str], observed: dict[str, list[str]]) -> list[str]:
    """Promote one text match with evidence, preserving search order for the rest."""
    linked = [path for path in names if path in observed]
    return list(dict.fromkeys(linked[:1] + names))[:3]


def rank(app: Application, task: str, record: dict | None = None) -> dict:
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
    return {
        "revision": graph.snapshot.revision,
        "task": task,
        "owners": owners,
        "brief": brief["tests"][:3],
        "names": names[:3],
        "combined": combined,
        "observed_owners_for_first": observed.get(first, []),
        "first_pytest": ["python", "-m", "pytest", "-q", "--", first] if first else None,
        "limits": "A file execution or read does not establish which behavior was checked. Keep full CI and consumer checks.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("task")
    parser.add_argument("--record", type=Path)
    args = parser.parse_args()
    os.environ["ANAXIGRAPH_EVIDENCE"] = "off"
    try:
        record = json.loads(args.record.read_text()) if args.record else None
        if args.record and not isinstance(record, dict):
            parser.error("Expected a test record object")
        with TemporaryDirectory() as folder:
            app = Application(args.checkout.resolve(), Path(folder) / "check.sqlite")
            print(json.dumps(rank(app, args.task, record), indent=2))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
