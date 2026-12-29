"""Propose a first pytest command from changed examples. Never run the analyzed project."""

from __future__ import annotations

import argparse
import ast
import json
import re
from pathlib import Path, PurePosixPath

from anaxigraph.indexing.discovery import discover
from anaxigraph.indexing.facts import is_test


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


def command_for_pytest(targets):
    return ["python", "-m", "pytest", "-q", "--", *targets] if targets else None


def unsupported_path(path):
    file = PurePosixPath(path)
    if not (file.match("test_*.py") or file.match("*_test.py")):
        return "support file or different naming convention"
    if not re.fullmatch(r"[\w][\w./-]*\.py", path):
        return "unsupported pytest path"
    return None


def suggest(baseline: Path, checkout: Path) -> dict:
    before, previous, old_notes = discover(baseline, ())
    after, current, new_notes = discover(checkout, ())
    files, examples, other = [], [], {}
    for path in sorted(before.files.keys() | after.files.keys()):
        if before.files.get(path) == after.files.get(path) or not is_test(path):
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
            if old is None or (path in before.files and path not in previous):
                other[path] = "cannot compare earlier definitions, use file"
                continue
            examples.extend(
                f"{path}::{name}" for name, body in found.items() if old.get(name) != body
            )
    return {
        "baseline": before.id,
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
    parser.add_argument("baseline", type=Path)
    parser.add_argument("checkout", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(suggest(args.baseline, args.checkout), indent=2))
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
