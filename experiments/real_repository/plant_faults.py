"""Plant faults in a clone, run the project's whole suite for each, and ask whether the
selection would have run every test file that then fails.

    uv run python experiments/real_repository/plant_faults.py /scratch/clone faults.json \\
        --run 'cd backend && python -m pytest tests -q --junitxml={out}/junit.xml' --out /scratch/trial

`faults.json` is a list of {"name", "path", "old", "new"}, which replaces the one occurrence
of `old`, or {"name", "path", "create"}, which adds a file. The clone needs a saved test
record (`anaxigraph record-tests`). `--run` is the project's own command, started in the
clone; it may write any number of JUnit reports into the folder `{out}`. The suite runs once
without a fault first, to learn which test files fail in this environment anyway.
Use a new output folder. The command should exit 0 on success, 1 on test failures and
another value when interrupted. Each invocation gets a fresh Python bytecode prefix.
"""

import argparse
import json
import os
import re
import shlex
import subprocess
import tempfile
from pathlib import Path

os.environ["ANAXIGRAPH_EVIDENCE"] = "off"
from anaxigraph.application import Application
from anaxigraph.indexing.test_record import junit_cases

options = argparse.ArgumentParser(description=__doc__.splitlines()[0])
options.add_argument("clone", type=Path)
options.add_argument("faults", type=Path)
options.add_argument("--run", required=True, help="Suite command; {out} is a folder for JUnit")
options.add_argument("--out", type=Path, required=True, help="Folder for reports and results")
args = options.parse_args()
clone = args.clone.resolve()
args.out.mkdir(parents=True, exist_ok=True)
results = args.out / "results.json"
faults = json.loads(args.faults.read_text())
names = [fault["name"] for fault in faults]
if "(no fault)" in names or len(set(names)) != len(names):
    raise SystemExit("Use distinct fault names and reserve (no fault) for the clean run")
if results.exists() or results.is_symlink():
    raise SystemExit("Existing results could describe a different run. Use a fresh --out folder.")
records = list((clone / ".anaxigraph-v2/test-records").glob("*.json"))
if len(records) != 1:
    raise SystemExit("Use a clone with one local suite record")
record = json.loads(records[0].read_bytes())


def suite(name: str) -> dict:
    """Run the whole suite, then ask what the selection for the checkout as it is leaves out."""
    label = re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-")[:80]
    folder = Path(tempfile.mkdtemp(prefix=label + "-", dir=args.out.resolve()))
    run = subprocess.run(
        args.run.format(out=shlex.quote(str(folder))),
        shell=True,
        cwd=clone,
        env=os.environ
        | {
            "PYTHONPYCACHEPREFIX": str(folder / "bytecode"),
            "PYTHONDONTWRITEBYTECODE": "1",
        },
    )
    if run.returncode not in (0, 1):
        raise SystemExit(f"{name}: suite command exited {run.returncode}")
    reports = sorted(folder.glob("*.xml"))
    if not reports:
        raise SystemExit(f"{name}: the run wrote no JUnit report into {folder}")
    if any(path.is_symlink() or not path.is_file() for path in reports):
        raise SystemExit(f"{name}: expected regular JUnit files in {folder}")
    app = Application(clone)
    [picked] = app.tests_for_change(full=True)["suites"]
    observed, failures = junit_cases(reports, record["run_root"], app._current().snapshot.files)
    missing = sorted(set(record["tests"]) - observed.keys())
    if missing:
        raise SystemExit(f"{name}: missing recorded test files {missing[:20]}")
    if bool(run.returncode) != bool(failures):
        raise SystemExit(f"{name}: suite exit {run.returncode} disagrees with JUnit failures")
    return picked | {"reports": folder.name, "failures": failures}


def planted(fault: dict) -> dict:
    target = clone / fault["path"]
    if not target.is_relative_to(clone) or target.resolve() != target:
        raise SystemExit(f"{fault['name']}: expected a file inside the clone without symlinks")
    original = None if "create" in fault else target.read_bytes()
    if original is None and target.exists():
        raise SystemExit(f"{fault['name']}: {fault['path']} already exists")
    if original is not None and original.count(fault["old"].encode()) != 1:
        raise SystemExit(f"{fault['name']}: expected the old text exactly once")
    changed = (
        fault["create"].encode()
        if original is None
        else original.replace(fault["old"].encode(), fault["new"].encode())
    )
    try:
        target.write_bytes(changed)
        return suite(fault["name"])
    finally:
        if original is None:
            target.unlink(missing_ok=True)
        else:
            target.write_bytes(original)


clean = suite("(no fault)")
before = clean["failures"]
done = {"(no fault)": {"failing_anyway": sorted(before), "reports": clean["reports"]}}
with results.open("x") as output:
    json.dump(done, output, indent=1)
print(f"failing on the clean checkout: {len(before)} test files")
for fault in faults:
    picked = planted(fault)
    new = {
        path: sorted(added)
        for path, failures in picked["failures"].items()
        if (added := failures - before.get(path, set()))
    }
    row = {key: picked[key] for key in ("status", "selected", "total", "time_share", "reports")}
    row.update(
        newly_failing=len(new),
        new_cases=new,
        missed=[] if picked["status"] == "all" else sorted(new.keys() - picked["test_files"]),
    )
    done[fault["name"]] = row
    results.write_text(json.dumps(done, indent=1))
    share = "unknown" if row["time_share"] is None else f"{row['time_share']:.0%}"
    print(
        f"{fault['name']:44s} {row['status']:9s} {row['selected']:4d} of {row['total']} files"
        f" ({share} of suite time); newly failing files: {len(new)};"
        f" missed {len(row['missed'])} {row['missed'][:5]}"
    )
