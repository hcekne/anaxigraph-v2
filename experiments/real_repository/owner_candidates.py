"""Can imports recover overlooked owners? Search only, with no change to test roles."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from collections import Counter
from dataclasses import replace
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory

from anaxigraph.analysis.guidance import _candidates
from anaxigraph.analysis.retrieval import rank_owners
from anaxigraph.application import Application

from .first_check import _names, planned_check
from .first_check import rank as rank_checks
from .keyword_search import bm25, toks


def _imports(graph, modules):
    paths = {node.id: node.path for node in graph.nodes}
    tests = {path for path, module in modules.items() if module.data.get("is_test")}
    ordinary = modules.keys() - tests
    return {
        paths[edge.target]
        for edge in graph.edges
        if edge.kind == "imports"
        and edge.resolution == "resolved"
        and paths.get(edge.source) in ordinary
        and paths.get(edge.target) in tests
    }


def _libraries(graph, imported):
    # Use the same top-level and Test class evidence as the first pytest suggestion.
    paths = (PurePosixPath(path) for path in imported - _names(graph).keys())
    return {
        str(path)
        for path in paths
        if path.match("test_*.py") and not {"tests", "__tests__"}.intersection(path.parts)
    }


def compare(app, task):
    graph = app._live()
    sources = app.indexer.captured_sources(graph.snapshot)
    modules = {node.path: node for node in graph.nodes if node.kind == "module"}
    imported = _imports(graph, modules)
    libraries = _libraries(graph, imported)
    documents = {path: Counter(toks(path + " " + text)) for path, text in sources.items()}

    def rank(extra):
        # Change only the module list in a temporary view passed to the product ranker.
        nodes = tuple(
            replace(node, data=node.data | {"is_test": False})
            if node.kind == "module" and node.path in extra
            else node
            for node in graph.nodes
        )
        eligible = {node.path: node for node in nodes if node.kind == "module"}
        matches = rank_owners(replace(graph, nodes=nodes), sources, task, cache=app._terms)
        return [node.path for node in _candidates(eligible, matches)]

    def search(extra):
        pool = {
            path: doc
            for path, doc in documents.items()
            if path in modules and (not modules[path].data.get("is_test") or path in extra)
        }
        return [path for path, _ in bm25(pool, task)[:3]]

    return {
        "parent": graph.snapshot.revision,
        "imported": sorted(imported),
        "libraries": sorted(libraries),
        "brief": rank(set()),
        "any_import": rank(imported),
        "library": rank(libraries),
        "search": search(set()),
        "library_search": search(libraries),
    }


def _git(root, *args):
    return subprocess.check_output(
        ["git", "-C", root, "-c", "core.hooksPath=/dev/null", *args], text=True
    )


def replay(root, package, through, count, *, checks=False):
    """Replay first-parent subjects in a private clone. Never switch the caller's branch."""
    package = PurePosixPath(package)
    if package.is_absolute() or ".." in package.parts or count < 1:
        raise ValueError("Choose a relative package directory and a positive count")
    source = root.resolve()
    end = _git(source, "rev-parse", "--verify", "--end-of-options", through + "^{commit}").strip()
    with TemporaryDirectory() as scratch:
        copy = Path(scratch) / "checkout"
        _git(source, "clone", "-q", "--shared", "--no-checkout", "--", source, copy)
        app = Application(copy, Path(scratch) / "map.sqlite")
        log = _git(copy, "log", "--first-parent", "-1000", "--format=%H %P%x09%s", end)
        for row in log.split("\n"):
            refs, _, task = row.partition("\t")
            if len(refs.split()) < 2:
                continue
            head, parent, *_ = refs.split()
            paths = _git(
                copy, "diff", "--no-renames", "--name-only", "--diff-filter=M", "-z", parent, head
            ).split("\0")
            targets = [
                p for p in paths if p.endswith(".py") and PurePosixPath(p).is_relative_to(package)
            ]
            if not 1 <= len(targets) <= 25:
                continue
            _git(copy, "checkout", "-q", "--detach", parent)
            result = compare(app, task)
            if result["parent"] != parent:
                raise ValueError("The mapped revision differs from the requested parent")
            if checks:
                suggestions = rank_checks(app, task)
                if suggestions["revision"] != parent or suggestions["owners"] != result["brief"]:
                    raise ValueError("The first checks must use the same revision and owners")
                tests = _names(app._current())
                names = [path for path, _ in bm25(tests, task)]
                result["checks"] = {
                    "targets": sorted(tests.keys() & set(paths)),
                    "planned": planned_check(app._current(), targets, names)["ranked"],
                    **{k: suggestions[k] for k in ("brief", "names", "linked_first", "linked_any")},
                }
            yield {"head": head, "task": task, "targets": targets, **result}
            count -= 1
            if not count:
                break


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("package")
    parser.add_argument("--through", default="HEAD")
    parser.add_argument("--count", type=int, default=60)
    parser.add_argument("--checks", action="store_true", help="Compare first pytest suggestions")
    args = parser.parse_args()
    os.environ["ANAXIGRAPH_EVIDENCE"] = "off"
    try:
        for row in replay(
            args.checkout, args.package, args.through, args.count, checks=args.checks
        ):
            print(json.dumps(row), flush=True)
    except (OSError, subprocess.CalledProcessError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
