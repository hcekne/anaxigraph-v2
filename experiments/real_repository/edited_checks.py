"""Propose a first pytest command from changed examples. Never run the analyzed project."""

from __future__ import annotations

import argparse
import ast
import hashlib
import io
import json
import os
import re
import subprocess
from collections import Counter
from pathlib import Path, PurePosixPath

from anaxigraph.indexing.discovery import MAX_INPUT_BYTES, _excluded, _git, discover
from anaxigraph.indexing.facts import is_test, symbol_id


def _fixture(decorator):
    target = decorator.func if isinstance(decorator, ast.Call) else decorator
    return getattr(target, "attr", getattr(target, "id", "")) in {"fixture", "yield_fixture"}


def example_definitions(source):
    """Compare definitions including decorators, ignoring comments and line movement."""
    definitions = {}
    try:
        module = ast.parse(source)
        for item in module.body:
            prefix, children = "", [item]
            if isinstance(item, ast.ClassDef) and item.name.startswith("Test"):
                prefix, children = item.name + "::", item.body
            for child in children:
                if (
                    isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and child.name.startswith("test_")
                    and not any(_fixture(d) for d in child.decorator_list)
                ):
                    key = prefix + child.name
                    if key in definitions:
                        return None
                    definitions[key] = ast.dump(child)
    except (SyntaxError, ValueError, RecursionError):
        return None
    return definitions


def _functions(path, files, sources):
    """Leave classes and conditional declarations for review. Keep unique siblings."""
    if path not in files:
        return {}, set(), []
    if path not in sources:
        return None
    bodies, duplicates, other = {}, set(), []
    try:
        for node in ast.parse(sources[path], type_comments=True).body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.name in bodies:
                    duplicates.add(node.name)
                bodies[node.name] = (ast.dump(node), node)
            else:
                other.append(ast.dump(node))
    except (SyntaxError, ValueError, RecursionError):
        return None
    return bodies, duplicates, other


def function_edits(baseline, graph, current, *, excluded=()):
    """Compare captured code. Only currently mapped functions can lead to callers."""
    from .call_arguments import compare_calls, declarations

    before, previous, notes = discover(baseline, excluded)
    after = graph.snapshot
    mapped = {n.id for n in graph.nodes if n.kind == "function"}
    counts = Counter((n.path, n.data.get("qualified_name")) for n in graph.nodes)
    edits = {"added": [], "changed": [], "removed": []}
    changes = {}
    review = {}
    for path in sorted(before.files.keys() | after.files.keys()):
        if before.files.get(path) == after.files.get(path):
            continue
        if not path.endswith(".py"):
            review[path] = "outside Python function comparison"
            continue
        old = _functions(path, before.files, previous)
        new = _functions(path, after.files, current)
        if old is None or new is None:
            review[path] = "unreadable source or parse failure"
            continue
        left, was_repeated, old_other = old
        right, now_repeated, new_other = new
        if old_other != new_other:
            review[path] = "other module statements changed"
        elif not left and not right and (path not in before.files or path not in after.files):
            review[path] = "module added or removed"
        for name in sorted(left.keys() | right.keys()):
            key = symbol_id(path, name)
            if name in was_repeated or name in now_repeated or counts[path, name] > 1:
                review[path] = "ambiguous definitions"
            elif name not in right:
                edits["removed"].append(key)
            elif key not in mapped:
                review[path] = "no matching function on the current map"
            elif name not in left:
                edits["added"].append(key)
            elif left[name][0] != right[name][0]:
                edits["changed"].append(key)
                changes[key] = declarations(left[name][1], right[name][1])
    diagnostics = [*notes, *graph.diagnostics]
    return {
        "baseline": before.id,
        "candidate": after.id,
        **edits,
        "arguments": compare_calls(graph, current, before, changes),
        "review": review,
        "partial_capture": any(
            note.endswith("not analyzed.") or "input could not be read" in note
            for note in diagnostics
        ),
        "diagnostics": diagnostics[:10],
        "diagnostic_count": len(diagnostics),
    }


def command_for_pytest(targets):
    return ["python", "-m", "pytest", "-q", "--", *targets] if targets else None


def unsupported_path(path):
    file = PurePosixPath(path)
    if not (file.match("test_*.py") or file.match("*_test.py")):
        return "support file or different naming convention"
    if not re.fullmatch(r"[\w][\w./-]*\.py", path):
        return "unsupported pytest path"
    return None


def _blobs(root, batch):
    """Request only regular blobs by object ID. No checkout filters or path expressions."""
    try:
        data = subprocess.check_output(
            ["git", "--no-replace-objects", "-C", root, "cat-file", "--batch"],
            input=b"".join(oid + b"\n" for _, oid, _ in batch),
            timeout=20,
        )
    except subprocess.SubprocessError as error:
        raise ValueError("Cannot read tests at HEAD") from error
    stream = io.BytesIO(data)
    for path, oid, size in batch:
        if stream.readline().split() != [oid, b"blob", str(size).encode()]:
            raise ValueError(f"Unexpected Git object for {path}")
        raw = stream.read(size)
        if len(raw) != size or stream.read(1) != b"\n":
            raise ValueError(f"Incomplete Git object for {path}")
        yield path, raw


def _test_blobs(after, notes):
    """Use the captured commit even if HEAD moves during the comparison."""
    root = Path(after.root)
    listing = after.revision and _git(
        root, "--no-replace-objects", "ls-tree", "-rlz", after.revision, "--", "."
    )
    if listing is None:
        raise ValueError("Need a readable Git HEAD or a separate baseline directory")
    batch, total = [], 0
    for entry in listing.split(b"\0"):
        if not entry:
            continue
        meta, name = entry.split(b"\t", 1)
        path = os.fsdecode(name)
        if _excluded(path, ()) or not is_test(path):
            continue
        mode, _, oid, length = meta.split()
        if mode not in (b"100644", b"100755"):
            notes.append(f"{path}: not a regular repository input; not analyzed.")
            continue
        # Remember deletions and uncomparable earlier files without reading them.
        size = int(length)
        if size > MAX_INPUT_BYTES or path not in after.files:
            if size > MAX_INPUT_BYTES:
                notes.append(f"{path}: exceeds {MAX_INPUT_BYTES}-byte input limit; not analyzed.")
            yield path, None
            continue
        if total + size > MAX_INPUT_BYTES or len(batch) >= 1024:
            yield from _blobs(root, batch)
            batch, total = [], 0
        batch.append((path, oid, size))
        total += size
    if batch:
        yield from _blobs(root, batch)


def suggest(baseline: Path | None, checkout: Path) -> dict:
    after, current, new_notes = discover(checkout, ())
    if baseline is None:
        earlier, previous, old_notes = {}, {}, []
        for path, raw in _test_blobs(after, old_notes):
            earlier[path] = hashlib.sha256(raw).hexdigest() if raw is not None else "unread"
            if (
                raw is not None
                and earlier[path] != after.files[path]
                and not unsupported_path(path)
            ):
                previous[path] = raw
        origin = {"baseline": None, "baseline_revision": after.revision}
    else:
        before, previous, old_notes = discover(baseline, ())
        earlier = before.files
        origin = {"baseline": before.id}
    files, examples, other = [], [], {}
    for path in sorted(earlier.keys() | after.files.keys()):
        if earlier.get(path) == after.files.get(path) or not is_test(path):
            continue
        if path not in after.files:
            other[path] = "absent from candidate map"
        elif problem := unsupported_path(path):
            other[path] = problem
        elif path not in current or (found := example_definitions(current[path])) is None:
            other[path] = "unreadable or ambiguous definitions"
        elif not found:
            other[path] = "no recognized pytest functions"
        else:
            files.append(path)
            old = example_definitions(previous.get(path, ""))
            if old is None or (path in earlier and path not in previous):
                other[path] = "cannot compare earlier definitions, use file"
                continue
            examples.extend(
                f"{path}::{name}" for name, body in found.items() if old.get(name) != body
            )
    return {
        **origin,
        "candidate": after.id,
        "edited_pytest": command_for_pytest(examples),
        "files_pytest": command_for_pytest(files),
        "other_test_paths": other,
        "capture_notes": {"baseline": old_notes, "candidate": new_notes},
        "limits": (
            "Run from the candidate root if these pytest conventions apply. Static suggestions "
            "do not establish collection or test results. Check fixtures, shared inputs, "
            "removals and consumers separately. Keep all required CI checks."
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path, nargs="?", help="default: checkout's Git HEAD")
    parser.add_argument("checkout", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(suggest(args.baseline, args.checkout), indent=2))
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
