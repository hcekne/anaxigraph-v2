"""Compare current call arguments with two declarations. Never import the project."""

from __future__ import annotations

import ast
from collections import Counter, defaultdict
from inspect import Parameter, Signature

from anaxigraph.indexing.redaction import redact


def _signature(node):
    """Keep parameter kinds and default presence. Never evaluate annotations or values."""
    if node.decorator_list:
        return None
    args = node.args
    positional = args.posonlyargs + args.args
    required = len(positional) - len(args.defaults)
    parameters = []
    for i, arg in enumerate(positional):
        kind = (
            Parameter.POSITIONAL_ONLY
            if i < len(args.posonlyargs)
            else Parameter.POSITIONAL_OR_KEYWORD
        )
        parameters.append(
            Parameter(arg.arg, kind, default=Parameter.empty if i < required else None)
        )
    if args.vararg:
        parameters.append(Parameter(args.vararg.arg, Parameter.VAR_POSITIONAL))
    for arg, default in zip(args.kwonlyargs, args.kw_defaults, strict=True):
        value = Parameter.empty if default is None else None
        parameters.append(Parameter(arg.arg, Parameter.KEYWORD_ONLY, default=value))
    if args.kwarg:
        parameters.append(Parameter(args.kwarg.arg, Parameter.VAR_KEYWORD))
    return Signature(parameters)


def declarations(old, new):
    try:
        return _signature(old), _signature(new)
    except ValueError:
        return None, None


def _shape(node):
    names = [kw.arg for kw in node.keywords]
    if None in names or any(isinstance(a, ast.Starred) for a in node.args):
        return None
    return len(node.args), tuple(sorted(names))


def _by_line(source):
    lines = defaultdict(set)
    try:
        for node in ast.walk(ast.parse(source, type_comments=True)):
            if isinstance(node, ast.Call):
                lines[node.lineno].add(_shape(node))
    except (SyntaxError, RecursionError, ValueError):
        return {}
    return lines


def _rejection(signature, shape):
    positional, names = shape
    kwargs = dict.fromkeys(names)
    # A keyword matching a positional-only name can go into **kwargs, even if
    # that positional parameter has a default. Older Signature.bind rejects it.
    params = signature.parameters.values()
    if any(p.kind == Parameter.VAR_KEYWORD for p in params):
        for p in params:
            if p.kind == Parameter.POSITIONAL_ONLY:
                kwargs.pop(p.name, None)
    try:
        signature.bind(*([None] * positional), **kwargs)
    except TypeError as error:
        return redact(str(error))
    return None


def _sites(graph, changed):
    if not changed:
        return {}
    providers = {node.id: node.path for node in graph.nodes if node.id in changed}
    sites = defaultdict(set)
    for edge in graph.edges:
        if (
            edge.kind == "calls"
            and edge.resolution == "resolved"
            and edge.target in changed
            and edge.path != providers[edge.target]
        ):
            sites[edge.path].add((edge.line, edge.target))
    return sites


def _compare(shapes, old, new):
    """Each graph edge has a line but no column. All calls there must agree on shape."""
    if not shapes:
        return "missing_source", None
    if None in shapes:
        return "unpacking", None
    if len(shapes) != 1:
        return "multiple_shapes", None
    [shape] = shapes
    _, names = shape
    if len(set(names)) != len(names):
        return "duplicate_keyword", None
    if _rejection(old, shape):
        return "earlier_rejected", None
    return None, _rejection(new, shape)


def compare_calls(graph, current, before, changes):
    signatures = {key: pair for key, pair in changes.items() if None not in pair}
    changed = {key: pair for key, pair in signatures.items() if pair[0] != pair[1]}
    sites = _sites(graph, changed)
    checked = count = 0
    issues = []
    unknown = Counter()
    for path in sorted(sites):
        lines = _by_line(current[path]) if path.endswith(".py") and path in current else {}
        for line, symbol in sorted(sites[path]):
            skip, reason = _compare(lines.get(line), *changed[symbol])
            if skip:
                unknown[skip] += 1
                continue
            checked += 1
            if reason:
                count += 1
                if count <= 20:
                    issues.append(
                        {
                            "path": path,
                            "line": line,
                            "symbol": symbol,
                            "reason": reason,
                            "caller_edited": before.files.get(path) != graph.snapshot.files[path],
                        }
                    )
    return {
        "changed_signatures": len(changed),
        "unsupported_functions": len(changes) - len(signatures),
        "checked": checked,
        "uncompared": dict(unknown),
        "mismatch_count": count,
        "mismatches": issues,
        "limits": (
            "At each mismatch, today's arguments fit the earlier declaration and fail the new one. "
            "Counts are by function, file and line for resolved calls in other files. "
            "Inspect dynamic use and behavior separately. Keep tests, CI and consumer checks."
        ),
    }
