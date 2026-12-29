"""Compare first pytest checks for a planned edit to an existing source line."""

from __future__ import annotations

import argparse
import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree

from coverage import CoverageData
from coverage.exceptions import CoverageException

from anaxigraph.contracts import Graph
from anaxigraph.indexing.discovery import discover
from anaxigraph.indexing.test_record import READS, _reports, junit_cases
from anaxigraph.indexing.test_run import digest, verify

from .keyword_search import bm25, toks


def _timings(junit):
    """Account for the full function, including all of its parameter cases."""
    seconds = defaultdict(float)
    cases = set()
    for row in ElementTree.parse(junit).iter("testcase"):
        identity = row.attrib["classname"], row.attrib["name"]
        if identity in cases or any(
            row.find(k) is not None for k in ("error", "failure", "skipped")
        ):
            raise ValueError("Need distinct passing JUnit cases")
        cases.add(identity)
        duration = float(row.attrib["time"])
        if not math.isfinite(duration) or duration < 0:
            raise ValueError("Invalid test duration")
        seconds[identity[0], identity[1].partition("[")[0]] += duration
    if not cases:
        raise ValueError("Empty JUnit report")
    return cases, seconds


def _functions(contexts, tests, junit):
    cases, times = _timings(junit)
    commands = {}
    seconds = {}
    for context in contexts:
        node, _, phase = context.rpartition("|")
        if phase != "run":
            continue
        function, bracket, parameter = node.partition("[")
        path, *names = function.split("::")
        if (
            path not in tests
            or not re.fullmatch(r"[\w][\w./-]*\.py", path)
            or not names
            or not all(name.isidentifier() for name in names)
        ):
            continue
        owner = ".".join([path[:-3].replace("/", "."), *names[:-1]])
        if (owner, names[-1] + bracket + parameter) not in cases:
            continue
        commands[context] = function
        seconds[function] = times[owner, names[-1]]
    return commands, seconds


class Recording:
    """Use the original root and the caller's unchanged pytest reports, outside the product map."""

    def __init__(self, root: Path, coverage: Path, reads: Path, junit: Path, run_root="."):
        folder = PurePosixPath(run_root)
        if folder.is_absolute() or ".." in folder.parts:
            raise ValueError("Need a working directory inside the checkout")
        snapshot, _, _ = discover(root, ())
        self.revision = snapshot.revision
        report = json.loads(reads.read_text())
        manifest = report["recording"]
        if manifest["revision"] != self.revision or manifest["root"] != str(root):
            raise ValueError("Need the original recording checkout and revision")
        # Verification only consumes the snapshot. It needs no symbols or edges.
        proof = verify(reads, Graph(snapshot, (), ()), coverage, [junit])
        _reports(reads)  # Reconcile worker identities and completion as when saving the record.
        paths, failed = junit_cases([junit], run_root, snapshot.files)
        if (
            proof.get("status") != "verified"
            or proof.get("observations") != READS
            or failed
            or not paths
        ):
            raise ValueError("Need a verified passing pytest recording")
        self.files = snapshot.files
        self.root = root
        self.run_root = str(folder)
        self.coverage = coverage
        self.expected = report["artifacts"]["coverage"]
        self.data = CoverageData(basename=str(coverage))
        self.data.read()
        tests = {
            str(PurePosixPath(p).relative_to(folder))
            for p in paths
            if PurePosixPath(p).is_relative_to(folder)
        }
        self.commands, self.seconds = _functions(self.data.measured_contexts(), tests, junit)

    def suggest(self, task: str, path: str, line: int) -> dict:
        if path not in self.files or type(line) is not int or line < 1:
            raise ValueError("Choose an original file and a positive line number")
        # CoverageData reads the database lazily, even after read().
        if digest(self.coverage) != self.expected:
            raise ValueError("Coverage changed since verification")
        contexts = self.data.contexts_by_lineno(str(self.root / path))
        files = {
            self.commands[c] for names in contexts.values() for c in names if c in self.commands
        }
        exact = {self.commands[c] for c in contexts.get(line, []) if c in self.commands}
        return {
            "revision": self.revision,
            "run_root": self.run_root,
            "path": path,
            "line": line,
            "file": _first(files, self.seconds, task),
            "exact": _first(exact, self.seconds, task),
            "limits": "A call-phase observation does not prove an assertion. Keep the wider test file, consumer checks and full CI.",
        }


def _first(functions, seconds, task):
    if not functions:
        return None
    scores = dict(bm25({name: Counter(toks(name)) for name in functions}, task))
    target = min(functions, key=lambda item: (-scores.get(item, 0), seconds[item], item))
    group = target.partition("::")[0]
    command = ["python", "-m", "pytest", "-q", "--"]
    return {
        "functions": len(functions),
        "name_match": target in scores,
        "recorded_seconds": round(seconds[target], 3),
        "first_pytest": [*command, target],
        "wider_pytest": [*command, group],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("task")
    parser.add_argument("path")
    parser.add_argument("line", type=int)
    parser.add_argument("--run-root", default=".")
    for name in ("coverage", "reads", "junit"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    try:
        run = Recording(
            args.checkout.resolve(), args.coverage, args.reads, args.junit, args.run_root
        )
        print(json.dumps(run.suggest(args.task, args.path, args.line), indent=2))
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        ElementTree.ParseError,
        CoverageException,
    ) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
