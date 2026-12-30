"""Replay merged pull requests against one recorded run: which tests would be picked?

Uses the product's own record reader and selection. Each pull request is simulated as "the
record was taken, then this change happened": its changed files are made to differ from the
record, with import-time code marked changed only where the pull request really changed it.

    uv run python experiments/real_repository/replay_tests.py /scratch/clone \\
        --coverage /scratch/run/.coverage --junit /scratch/run/junit.xml \\
        --reads /scratch/run/.anaxigraph-reads.json \\
        --suite backend --scope backend/ --run-root backend --recorded-root /path/of/recording

The clone must be at the commit the suite was recorded at. Project code is never executed.
"""

import argparse
import collections
import json
import statistics
from pathlib import Path
from typing import TYPE_CHECKING

from anaxigraph.indexing import index
from anaxigraph.indexing.test_record import record_from_coverage

if TYPE_CHECKING or __package__:
    from . import reach_report
else:
    import reach_report


def describe(replay):
    record, reads = replay.record, replay.reads
    print(
        f"record: {len(replay.tests)} test files, {len(record['executed'])} executed sources, "
        f"{len(record['imports'])} loaded modules ({len(replay.whole)} with functions that ran "
        f"outside any test), {len(record['unloaded'])} known not to be loaded, "
        f"{len(record['files'])} files compared, {len(json.dumps(record)) / 1e6:.2f} MB"
    )
    if reads:
        print(
            f"reads: {len(reads['opened'])} files read by tests, "
            f"{len(reads['by_modules']['opened'])} read while a module was imported, "
            f"{len(reads['listed'])} folders scanned, {len(reads['started'])} test files started a process"
        )
    unchanged = replay.pick([])
    print("unchanged checkout:", {k: unchanged[k] for k in ("status", "selected", "total")})

    def share(numbers):
        if not any(record["seconds"]):
            return "unknown share"
        return f"{replay.share(replay.numbered(numbers)):.1%}"

    seen = {i for found in record["executed"].values() for i in found}
    for kind in ("opened", "listed"):
        seen.update(i for found in reads.get(kind, {}).values() for i in found)
    unseen = set(range(len(replay.tests))) - seen
    print(f"tests with no recorded input: {len(unseen)} files, {share(unseen)} of suite time")
    if reads:
        started = set(reads["started"])
        print(
            f"tests that started another process: {len(started)} files, {share(started)} of suite time; "
            f"together with the above {share(unseen | started)}, selected for every change"
        )


def rows_for(replay, limit):
    rows = []
    changes = reach_report.past_changes(replay, "pulls", limit, scan_limit=600, imports_only=True)
    for change in changes:
        files = change["files"]
        scoped = [item for item in files if item[1].startswith(replay.scope)]
        inputs = files if replay.reads else scoped
        picked = replay.pick(inputs)
        needed = replay.needed(scoped)
        rows.append(
            dict(
                pr=int(change["change"][1:]),
                files=len(scoped),
                status=picked["status"],
                share=picked["selected"] / picked["total"] if picked["total"] else None,
                time=picked["time_share"],
                floor=replay.share(needed) if any(replay.record["seconds"]) else None,
                missed=len(needed - set(picked["test_files"])),
                why=picked["everything_because"][:2],
                body_only=sum(same for _, _, same in inputs),
                rules=[(r["rule"][:28], r["tests"]) for r in picked["because"][:3]],
            )
        )
    return rows


def dist(values):
    if None in values:
        return "unknown"
    v = sorted(values)
    n = len(v)
    return (
        f"median {statistics.median(v):.0%}, p25 {v[n // 4]:.0%}, "
        f"p75 {v[(3 * n) // 4]:.0%}, mean {statistics.mean(v):.0%}"
    )


def summarize(rows):
    print(f"\nfix/feature pull requests touching the suite's scope: {len(rows)}")
    if not rows:
        return
    times = [row["time"] for row in rows]
    print("picked, share of suite time:        ", dist(times))
    print("picked, share of test files:        ", dist([r["share"] for r in rows]))
    print(
        "executed-or-changed tests only:     ",
        dist([r["floor"] for r in rows]),
        "(what a rule without any broadening would pick)",
    )
    whole = sum(r["status"] == "all" for r in rows)
    if None not in times:
        print(
            "whole suite selected:",
            whole,
            "| under 20% of time:",
            sum(t < 0.2 for t in times),
            "| 20-50%:",
            sum(0.2 <= t < 0.5 for t in times),
            "| 50-99%:",
            sum(0.5 <= r["time"] < 0.995 and r["status"] != "all" for r in rows),
        )
    else:
        print("whole suite selected:", whole)
    print(
        "pull requests where a test that executed or read a changed file, or a changed test, was left out:",
        sum(r["missed"] > 0 for r in rows),
    )
    reasons: collections.Counter[str] = collections.Counter()
    for row in rows:
        for why in row["why"][:1]:
            path, separator, reason = why.partition(": ")
            kind = "migration" if "/migrations/" in path else Path(path).suffix or Path(path).name
            reasons[reason[:60] + " | " + kind if separator else why] += 1
    print("first reason the whole suite was selected:")
    for reason, count in reasons.most_common(12):
        print(f"   {count:3d}  {reason}")


def main(arguments=None):
    options = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    options.add_argument("clone", type=Path)
    options.add_argument("--coverage", type=Path, required=True)
    options.add_argument("--junit", type=Path, nargs="+")
    options.add_argument("--reads", type=Path, help="Reads recorder report of the same run")
    options.add_argument("--suite", required=True)
    options.add_argument("--scope", nargs="+", required=True)
    options.add_argument("--run-root", default=".")
    options.add_argument("--recorded-root")
    options.add_argument("--limit", type=int, default=200)
    options.add_argument("--json", type=Path, help="Write the per-pull-request rows here")
    args = options.parse_args(arguments)
    if args.limit < 1:
        options.error("--limit must be positive")
    repo = args.clone.resolve()
    graph = index(repo)
    record = record_from_coverage(
        graph,
        args.coverage,
        suite=args.suite,
        scope=args.scope,
        run_root=args.run_root,
        recorded_root=args.recorded_root or str(repo),
        junit=args.junit,
        reads=args.reads,
    )
    replay = reach_report.Replay(repo, record, graph=graph)
    describe(replay)
    rows = rows_for(replay, args.limit)
    summarize(rows)
    if args.json:
        args.json.write_text(json.dumps(rows))


if __name__ == "__main__":
    main()
