"""Explainable module retrieval from captured facts and current semantic annotations."""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from typing import Any

from anaxigraph.contracts import SOURCE_SUFFIXES, Graph, Node

from .guidance import test_locations

_STOP = set(
    "the and for with from into that this when only keep verify add use support make "
    "after before then their its are not all change improve implement should existing".split()
)
_COMMAND = re.compile(r"(?<![\w-])(?:--[a-z]\w*(?:-\w+)*|[a-z]\w*(?:-\w+)+)(?![\w-])")


def _terms(text: str) -> set[str]:
    text = re.sub(r"([a-z])([A-Z])", r"\1 \2", text)
    words = set(re.findall(r"[a-z][a-z0-9]{2,}", text.lower())) - _STOP
    return {
        word[:-1]
        if len(word) > 4 and word.endswith("s") and not word.endswith(("ss", "us", "is"))
        else word
        for word in words
    }


def _mentioned(task: str, identity: str) -> bool:
    if identity.lower() not in task.lower():  # Thousands of identities; few are even present.
        return False
    return bool(re.search(r"(?<![\w/])" + re.escape(identity) + r"(?![\w/])", task, re.I))


def _semantic(module: Node) -> str:
    if module.data.get("annotation_status") != "current":
        return ""
    annotation = module.data.get("annotation", {})
    return " ".join(
        [annotation.get("overview", ""), annotation.get("detail", "")]
        + annotation.get("capabilities", [])
        + [item.get("overview", "") for item in annotation.get("functions", [])]
        + [item.get("statement", "") for item in annotation.get("contracts", [])]
    )


def _literal(source: str, commands: list[str]) -> tuple[str, int] | None:
    for command in commands:
        if command in source:
            for quote in ("'", '"', "`"):
                start = source.find(quote + command + quote)
                if start >= 0:
                    return command, 1 + source.count("\n", 0, start)
    return None


def _score_fields(fields, weights) -> tuple[dict[str, float], list[str]]:
    scores, reasons = {}, []
    for name, (terms, weight) in fields.items():
        if terms:
            scores[name] = round(sum(weights[word] for word in sorted(terms)) * weight, 3)
            reasons.append(f"{name}: {', '.join(sorted(terms)[:4])}")
    return scores, reasons


def _match(module, symbols, source_terms, task, weights, literal) -> dict[str, Any]:
    words = weights.keys()
    mentioned = (node for node in symbols if _mentioned(task, node.name))
    exact = max(mentioned, key=lambda node: "_" in node.name, default=module)
    path_match = _mentioned(task, module.path) or _mentioned(task, module.path.rsplit("/", 1)[-1])
    # One repeated word in path, definitions and source should count less than two topics.
    fields = {
        "path": (words & _terms(module.path), 0.4),
        "symbols": (words & _terms(" ".join(node.name for node in symbols)), 0.4),
        "source": (words & source_terms, 1),
        "current_annotation": (words & _terms(_semantic(module)), 1),
    }
    scores, reasons = _score_fields(fields, weights)
    line = exact.line
    if literal:
        scores["literal"] = 20.0
        reasons.insert(0, f"literal: {literal[0]}")
        line = literal[1]
    if path_match or exact is not module:
        kind = "exact_path" if path_match else "exact_symbol"
        scores[kind] = 20.0 if path_match or "_" in exact.name else 2.0
        if scores[kind] == 20:
            line = exact.line
        reasons.insert(0, f"{kind}: {module.path if path_match else exact.name}")
    return {
        "id": module.id,
        "name": module.name,
        "path": module.path,
        "score": round(sum(scores.values()), 3),
        "match_scores": scores,
        "match_reasons": reasons,
        "evidence": [{"path": module.path, "line": line}],
        "source_terms": sorted(words & source_terms),
        "is_test": bool(module.data.get("is_test")),
        "matched_symbol": exact.name,
        "explicit_match": scores.get("exact_path", scores.get("exact_symbol")) == 20.0,
        "annotation_status": module.data.get("annotation_status", "missing"),
    }


def _documents(
    graph: Graph, sources: dict[str, str], cache: dict[str, tuple[str, set[str]]] | None
) -> dict[str, set[str]]:
    """Each file's terms, taken once per content when the caller keeps a cache."""
    if cache is None:
        return {path: _terms(text) for path, text in sources.items()}
    documents = {}
    for path, text in sources.items():
        fingerprint = graph.snapshot.files.get(path, "")
        known = cache.get(path)
        if known is None or known[0] != fingerprint:
            known = cache[path] = (fingerprint, _terms(text))
        documents[path] = known[1]
    for path in cache.keys() - sources.keys():
        del cache[path]
    return documents


def rank_owners(
    graph: Graph,
    sources: dict[str, str],
    task: str,
    limit: int | None = 12,
    cache: dict[str, tuple[str, set[str]]] | None = None,
) -> list[dict[str, Any]]:
    """Aggregate before limiting; repeated symbols cannot crowd out other modules.

    Scores are retrieval hints, not confidence or proof of ownership. Stale annotations
    contribute no terms. Nothing reads or executes project code here.
    """
    modules = {
        node.path: node
        for node in graph.nodes
        if node.kind == "module"
        and node.path.endswith(SOURCE_SUFFIXES)
        and node.data.get("parse_status", "parsed") == "parsed"
    }
    symbols: dict[str, list[Node]] = defaultdict(list)
    for node in graph.nodes:
        if node.kind in {"function", "class", "interface"}:
            symbols[node.path].append(node)
    words = _terms(task)
    commands = [token for token in _COMMAND.findall(task) if len(token) <= 80][:8]
    documents = _documents(graph, sources, cache)
    frequency = Counter(word for terms in documents.values() for word in words & terms)
    weights = {word: 1 + math.log((1 + len(documents)) / (1 + frequency[word])) for word in words}
    ranked = [
        _match(
            node,
            symbols[path],
            documents.get(path, set()),
            task,
            weights,
            _literal(sources.get(path, ""), commands),
        )
        for path, node in modules.items()
    ]
    ranked = [row for row in ranked if row["score"]]
    return sorted(
        ranked,
        key=lambda row: (
            -int("exact_path" in row["match_scores"]),
            -int(row["explicit_match"]),
            row["is_test"] and not row["explicit_match"],
            -int("literal" in row["match_scores"]),
            -row["score"],
            row["path"],
        ),
    )[:limit]


def _unresolved_imports(graph: Graph, paths: set[str], words: set[str]) -> dict[str, list[dict]]:
    names = {n.id: n.name for n in graph.nodes if n.path in paths and n.kind == "external"}
    calls: dict[str, set[str]] = defaultdict(set)
    result: dict[str, list[dict]] = defaultdict(list)
    for edge in graph.edges:
        if edge.target not in names or edge.resolution != "unresolved":
            continue
        name = names[edge.target]
        if edge.kind == "calls":
            calls[edge.path].add(name)
        elif (
            edge.kind == "imports" and re.fullmatch(r"[\w.]{1,140}", name) and words & _terms(name)
        ):
            result[edge.path].append({"name": name, "line": edge.line})
    # A same-named call makes an import worth reading first. Aliases may hide other uses.
    for path, items in result.items():
        items.sort(key=lambda item: item["name"].rsplit(".", 1)[-1] not in calls[path])
        del items[3:]
    return result


def _test_line(row: dict, source: str, fallback: int) -> int:
    if "literal" in row["match_scores"] or row["explicit_match"]:
        return row["evidence"][0]["line"]
    if row["path"].endswith(".py"):
        return fallback
    words = set(row["source_terms"])
    best = 0
    for line, text in enumerate(source.splitlines(), 1):
        if re.search(r"\b(?:it|test)(?:\.\w+)*\s*\(", text):
            hits = len(words & _terms(text))
            if hits > best:
                fallback, best = line, hits
    return fallback


def first_checks(
    graph: Graph, ranked: list[dict], task: str, sources: dict[str, str]
) -> dict | None:
    """Independent search leads, including tests that reach code outside the checkout."""
    candidates = [
        row
        for row in ranked
        if row["is_test"]
        and (
            len(row["source_terms"]) >= 2
            or "literal" in row["match_scores"]
            or row["explicit_match"]
        )
    ]
    lines = test_locations(graph, {row["path"] for row in candidates})
    selected = [row for row in candidates if row["path"] in lines][:3]
    if not selected:
        return None
    imports = _unresolved_imports(graph, {row["path"] for row in selected}, _terms(task))
    matches = []
    for row in selected:
        path = row["path"]
        matches.append(
            {
                "path": path,
                "line": _test_line(row, sources.get(path, ""), lines[path]),
                "terms": row["source_terms"][:6],
                "unresolved_imports": imports.get(path, []),
            }
        )
    return {
        "matches": matches,
        "advice": "Task text matches. Check imports for code in other packages. Reproduce the behavior here first. Verify collection and keep full consumer and CI checks.",
    }
