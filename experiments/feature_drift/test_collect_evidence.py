"""Real qualification collection plus refusal of unknown or changed evidence."""

import copy
import importlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import collect_evidence as collector  # noqa: E402
import metrics  # noqa: E402

from anaxigraph.application import Application  # noqa: E402
from anaxigraph.indexing import IndexSession  # noqa: E402
from experiments.declared_ci.ci_obligations import REPORT_PATH, audit_selection  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
planning = importlib.import_module("experiments.declared_ci.planning")

TEST = "tests/test_lib.py::test_a"


@pytest.mark.parametrize("selected", [[], [0], list(range(30)), [0, 2, 4, 7, 29]])
def test_reference_encoder_chooses_only_a_smaller_lossless_representation(selected):
    tests = [f"tests/test_lib.py::test_a[{n}]" for n in range(30)]
    encoded = collector.references([tests[n] for n in selected], dict(zip(tests, range(30))))
    if isinstance(encoded, dict):
        decoded = [n for start, stop in encoded["ranges"] for n in range(start, stop)]
        assert len(json.dumps(encoded, separators=(",", ":"))) < len(
            json.dumps(selected, separators=(",", ":"))
        )
    else:
        decoded = encoded
        assert encoded == selected
    assert decoded == selected


@pytest.fixture
def candidate(tmp_path):
    repo = tmp_path / "candidate"
    repo.mkdir()
    (repo / "lib.py").write_text("def increment(x):\n    return x + 1\n")
    (repo / "tests").mkdir()
    (repo / "tests/test_lib.py").write_text(
        "from lib import increment\n"
        "def test_a():\n    assert increment(0) == 1\n"
        "def test_b():\n    assert increment(1) == 2\n"
        "def test_c():\n    assert increment(2) == 3\n"
    )
    return repo


def observed(monkeypatch):
    monkeypatch.setattr(collector, "environment", lambda repo: {"python": "synthetic-test-only"})
    monkeypatch.setattr(metrics, "collect", lambda repo, targets: [TEST])
    monkeypatch.setattr(metrics, "select", lambda repo, paths: (["ALL"], 0.0))
    monkeypatch.setattr(
        metrics,
        "coverage_by_test",
        lambda repo: ({"lib.py": {2: {TEST}}}, {"returncode": 0, "tests": 1, "passed": 1}),
    )


def test_real_cli_report_observes_omissions_and_measures_supplied_change(
    candidate, sample_pytest_plugins
):
    interpreter = Path(os.environ.get("COLLECT_EVIDENCE_TEST_PYTHON", sys.executable)).absolute()
    ready = subprocess.run([str(interpreter), "-c", "import pytest_cov"], capture_output=True)
    if ready.returncode:
        pytest.skip("Set COLLECT_EVIDENCE_TEST_PYTHON to a venv interpreter with pytest-cov")
    (candidate / ".venv").symlink_to(interpreter.parent.parent, target_is_directory=True)
    (candidate / "selector.py").write_text(
        "import sys\nsys.stdin.read()\nprint('tests/test_lib.py::test_a')\n"
    )
    (candidate / "ci.json").write_text(json.dumps({"select": [".venv/bin/python", "selector.py"]}))
    output = candidate / REPORT_PATH
    command = [
        sys.executable,
        str(Path(collector.__file__)),
        "--repo",
        str(candidate),
        "--output",
        str(output),
        "--measure-diff",
        "--changed",
        "lib.py",
    ]
    result = subprocess.run(command, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    value = json.loads(output.read_text())
    snapshot = IndexSession(candidate).snapshot()
    audited = audit_selection(value, snapshot.files, collector.environment(candidate))
    assert audited["status"] == "reported_gap"
    assert audited["omitted_execution_pairs"] == 2
    assert value["inputs"] == {p: f for p, f in snapshot.files.items() if p != REPORT_PATH}
    assert value["tests"] == [f"tests/test_lib.py::test_{suffix}" for suffix in "abc"]
    [library] = [row for row in value["files"] if row["path"] == "lib.py"]
    assert library["executing"] == [0, 1, 2] and library["selected"] == [0]
    assert value["faults"] == []
    measurement = value["measurement"]
    assert measurement["full_passed"] and measurement["selected_passed"]
    assert measurement["tests_selected"] == 1 and measurement["tests_total"] == 3
    assert measurement["full_seconds"] > 0 and measurement["selected_seconds"] > 0
    assert len(value["environment"]["distributions_sha256"]) == 64
    refreshed = subprocess.run(command, capture_output=True, text=True, timeout=60)
    assert refreshed.returncode == 0, refreshed.stderr
    assert json.loads(output.read_text())["inputs"] == value["inputs"]
    assert list(output.parent.iterdir()) == [output]


@pytest.mark.parametrize("coverage,code", [({}, 0), ({"lib.py": {2: {TEST}}}, 1)])
def test_missing_or_failed_coverage_never_becomes_zero_filled_report(
    candidate, monkeypatch, coverage, code
):
    observed(monkeypatch)
    monkeypatch.setattr(metrics, "coverage_by_test", lambda repo: (coverage, {"returncode": code}))
    output = candidate.parent / "report.json"
    with pytest.raises(ValueError, match="coverage data"):
        collector.write_report(candidate, output)
    assert not output.exists()


def test_partial_collection_failure_is_not_accepted_as_complete(candidate, monkeypatch):
    monkeypatch.setattr(
        metrics, "run", lambda *a, **kw: subprocess.CompletedProcess([], 2, TEST, "error")
    )
    assert metrics.collect(candidate, ["ALL"]) is None


def test_selector_failure_refuses_report(candidate, monkeypatch):
    observed(monkeypatch)
    monkeypatch.setattr(metrics, "select", lambda repo, paths: (None, 0))
    with pytest.raises(ValueError, match="Selector"):
        collector.report(candidate)


def test_changed_inputs_and_environment_refuse_report(candidate, monkeypatch):
    observed(monkeypatch)

    def mutate(repo, paths):
        (repo / "lib.py").write_text("changed = True\n")
        return ["ALL"], 0

    monkeypatch.setattr(metrics, "select", mutate)
    with pytest.raises(ValueError, match="changed during"):
        collector.report(candidate)
    observed(monkeypatch)
    contexts = iter([{"python": "before"}, {"python": "after"}])
    monkeypatch.setattr(collector, "environment", lambda repo: next(contexts))
    with pytest.raises(ValueError, match="changed during"):
        collector.report(candidate)


def test_output_limits_atomic_no_overwrite_and_symlinks(candidate, monkeypatch):
    output = candidate.parent / "report.json"
    monkeypatch.setattr(
        collector, "report", lambda repo, changed: {"test": "x" * collector.MAX_BYTES}
    )
    with pytest.raises(ValueError, match="1 MB"):
        collector.write_report(candidate, output)
    assert not output.exists()
    monkeypatch.setattr(collector, "report", lambda repo, changed: {"test": "bounded"})
    collector.write_report(candidate, output)
    with pytest.raises(FileExistsError, match="overwrite"):
        collector.write_report(candidate, output)
    assert json.loads(output.read_text()) == {"test": "bounded"}
    with pytest.raises(ValueError, match="In-repository output"):
        collector.write_report(candidate, candidate / "other.json")
    link = candidate.parent / "link"
    link.symlink_to(candidate, target_is_directory=True)
    with pytest.raises(ValueError, match="Symlink"):
        collector.write_report(candidate, link / "report.json")
    with pytest.raises(ValueError, match="Symlink"):
        collector.write_report(link, candidate.parent / "new.json")


def test_empty_selection_measurement_executes_no_selected_assertions(candidate, monkeypatch):
    monkeypatch.setattr(metrics, "select", lambda repo, paths: ([], 0))
    calls = []

    def run(repo, targets):
        calls.append(targets)
        return True, 0.25

    monkeypatch.setattr(metrics, "run_tests", run)
    measured = collector.measure_diff(candidate, ["lib.py"], [TEST])
    assert calls == [["ALL"]]
    assert measured["selected_passed"] is None and measured["selected_seconds"] == 0
    assert measured["tests_selected"] == 0


def test_unknown_coverage_test_id_refuses_report(candidate, monkeypatch):
    observed(monkeypatch)
    monkeypatch.setattr(
        metrics,
        "coverage_by_test",
        lambda repo: ({"lib.py": {2: {"tests/test_unknown.py::test_missing"}}}, {"returncode": 0}),
    )
    with pytest.raises(ValueError, match="was not collected"):
        collector.report(candidate)


def test_optional_timing_requires_changed_paths(candidate):
    output = candidate.parent / "report.json"
    command = [
        sys.executable,
        str(Path(collector.__file__)),
        "--repo",
        str(candidate),
        "--output",
        str(output),
        "--measure-diff",
    ]
    result = subprocess.run(command, capture_output=True, text=True, timeout=10)
    assert result.returncode == 2 and "--changed" in result.stderr
    assert not output.exists()


def test_long_valid_node_id_survives_complete_producer_pipeline(candidate, monkeypatch):
    observed(monkeypatch)
    identity = "tests/test_lib.py::test_a[" + "long-parameter" * 400 + "]"
    monkeypatch.setattr(metrics, "collect", lambda repo, targets: [identity])
    monkeypatch.setattr(
        metrics,
        "coverage_by_test",
        lambda repo: ({"lib.py": {2: {identity}}}, {"returncode": 0, "tests": 1, "passed": 1}),
    )
    output = candidate.parent / "long-id-report.json"
    collector.write_report(candidate, output)
    value = json.loads(output.read_text())
    assert value["tests"] == [identity] and value["files"][0]["executing"] == [0]
    assert (
        audit_selection(value, collector.inventory(candidate), value["environment"])["status"]
        == "reported_passed"
    )


def test_candidate_src_precedes_borrowed_editable_and_inherited_packages(candidate, monkeypatch):
    package = candidate / "src/anaxigraph"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("origin = 'candidate-src'\n")
    inherited = candidate.parent / "inherited"
    (inherited / "anaxigraph").mkdir(parents=True)
    (inherited / "anaxigraph/__init__.py").write_text("origin = 'inherited-conflict'\n")
    monkeypatch.setenv("PYTHONPATH", str(inherited))
    env = metrics.candidate_env(candidate)
    assert env["PYTHONPATH"].split(os.pathsep) == [
        str(candidate),
        str(candidate / "src"),
        str(inherited),
    ]
    # The test interpreter also has this project's editable anaxigraph installed.
    result = metrics.run(
        [sys.executable, "-c", "import anaxigraph; print(anaxigraph.origin)"], candidate, 10, env
    )
    assert result.returncode == 0 and result.stdout.strip() == "candidate-src"


def test_canonical_refresh_keeps_last_valid_report_on_failure(candidate, monkeypatch):
    output = candidate / REPORT_PATH
    monkeypatch.setattr(collector, "report", lambda repo, changed: {"generation": 1})
    collector.write_report(candidate, output)
    monkeypatch.setattr(collector, "report", lambda repo, changed: {"generation": 2})
    collector.write_report(candidate, output)
    last_valid = output.read_bytes()
    assert json.loads(last_valid) == {"generation": 2}

    def failed(repo, changed):
        raise ValueError("failed source evidence")

    monkeypatch.setattr(collector, "report", failed)
    with pytest.raises(ValueError, match="failed source evidence"):
        collector.write_report(candidate, output)
    monkeypatch.setattr(
        collector, "report", lambda repo, changed: {"oversized": "x" * collector.MAX_BYTES}
    )
    with pytest.raises(ValueError, match="1 MB"):
        collector.write_report(candidate, output)
    assert output.read_bytes() == last_valid
    assert list(output.parent.iterdir()) == [output]


@pytest.mark.parametrize("result", [{"tests": 1}, {"passed": 0}, {"tests": True, "passed": True}])
def test_inconsistent_coverage_inventory_cannot_replace_the_report(candidate, monkeypatch, result):
    observed(monkeypatch)
    (candidate / "ci.json").write_text("{}")
    monkeypatch.setattr(
        metrics,
        "coverage_by_test",
        lambda repo: ({"lib.py": {2: {TEST}}}, {"returncode": 0, **result}),
    )
    output = candidate / REPORT_PATH
    collected = collector.quality_report(candidate, output, seed=1, mutants=0, changed=["lib.py"])
    assert collected["report"] is None and not output.exists()
    assert "coverage" in collected["error"]


def test_interrupted_mutant_keeps_the_last_report_and_raw_observations(candidate, monkeypatch):
    observed(monkeypatch)
    (candidate / "ci.json").write_text("{}")
    output = candidate / REPORT_PATH
    caught = {"file": "lib.py", "caught_by_suite": True, "caught_by_selection": True}
    sample = {
        "planted": 2,
        "caught_by_suite": 2,
        "missed_by_selection": 0,
        "unverified": 0,
        "details": [caught, caught],
    }
    monkeypatch.setattr(metrics, "plant_bugs", lambda *args: copy.deepcopy(sample))

    def collect():
        return collector.quality_report(candidate, output, seed=1, mutants=2, changed=["lib.py"])

    assert collect()["error"] is None
    previous = output.read_bytes()
    sample["details"][1] = {**caught, "caught_by_selection": None, "verification_error": True}
    for count in (1, 0):  # Even a misleading zero cannot suppress a recorded error.
        sample["unverified"] = count
        result = collect()
        assert result["ci"]["mutants"] == sample and result["report"] is None
        assert "fault" in result["error"].lower()
        assert output.read_bytes() == previous
    sample.pop("details")
    assert collect()["report"] is None
    assert output.read_bytes() == previous


def test_large_observation_fixture_is_published_and_read_by_the_runtime(candidate, monkeypatch):
    """A scaled fixture exercises real file publication/read without running candidate code."""
    tests = [f"tests/test_lib.py::test_a[{n}]" for n in range(2000)]
    paths = ["lib.py", *[f"source_{n}.py" for n in range(99)]]
    for path in paths:
        (candidate / path).write_text("value = 1\n")
    (candidate / "tests/test_lib.py").write_text(
        "import pytest\n@pytest.mark.parametrize('case', range(2000))\n"
        "def test_a(case):\n    assert case >= 0\n"
    )
    context = {"python": "synthetic-codec-fixture"}
    monkeypatch.setattr(collector, "environment", lambda repo: context)
    quality = {
        "collection_complete": True,
        "coverage_run": {"returncode": 0, "tests": 2000, "passed": 2000, "seconds": 1.0},
        "tests_collected": 2000,
        "selector": "ok",
        "selector_failures": 0,
        "mutants": {
            "planted": 1,
            "caught_by_suite": 1,
            "missed_by_selection": 0,
            "details": [{"file": "lib.py", "caught_by_suite": True, "caught_by_selection": True}],
        },
        "change_selection": {"selected_tests": tests},
        "observations": {
            "tests": tests,
            "coverage_present": True,
            "files": [{"path": path, "executing": tests, "selected": tests} for path in paths],
        },
    }
    monkeypatch.setattr(metrics, "ci_quality", lambda *args, **kwargs: copy.deepcopy(quality))
    output = candidate / REPORT_PATH
    result = collector.quality_report(candidate, output, seed=1, mutants=1, changed=["lib.py"])
    assert result["error"] is None
    compact = json.loads(output.read_text())
    legacy = copy.deepcopy(compact)
    legacy["version"] = 1
    for row in legacy["files"]:
        row.update(executing=list(range(2000)), selected=list(range(2000)))
    legacy["change_selection"]["selected_tests"] = list(range(2000))
    assert len(json.dumps(legacy, separators=(",", ":")).encode()) > collector.MAX_BYTES
    assert output.stat().st_size < collector.MAX_BYTES
    assert compact == result["report"] and compact["version"] == 2
    assert compact["tests"] == tests and len(compact["files"]) == len(paths)
    assert compact["suite"] == legacy["suite"] and compact["faults"] == legacy["faults"]
    fingerprints = collector.inventory(candidate)
    expected = audit_selection(
        legacy, fingerprints, context, require_suite=True, actual_changed_paths=["lib.py"]
    )
    assert expected["status"] == "reported_passed"
    assert (
        audit_selection(
            compact, fingerprints, context, require_suite=True, actual_changed_paths=["lib.py"]
        )
        == expected
    )
    app = Application(candidate)
    app.scan()
    read = planning.plan(app, changed_paths=["lib.py"], runtime_context=context)[
        "selection_evidence"
    ]
    assert read["status"] == "reported_passed"
    assert read["tests_total"] == 2000 and read["files_total"] == 100
    assert read["report_fingerprint"] == app._current().snapshot.files[REPORT_PATH]
