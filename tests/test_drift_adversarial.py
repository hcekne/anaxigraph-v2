"""Concrete regressions must fail the benchmark's independent safety probes."""

import importlib
import json
import os
import py_compile
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.fixture
def drift(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    return tuple(
        importlib.import_module(f"experiments.drift.{name}")
        for name in ("fixture", "oracle", "delivery")
    )


def seed(root, stage, fixture):
    spec = fixture.specification(stage, fixture.identities(8, 8))
    fixture.write(root, fixture.files(spec, coupled=False))
    return spec


def assert_passed(result):
    assert all(row["passed"] for row in result["checks"].values()), result
    assert result["unchanged"]


def test_declared_check_starts_without_loading_the_launcher_tools(tmp_path, drift):
    fixture, oracle, _ = drift
    spec = seed(tmp_path, 0, fixture)
    name = spec["active"][0]
    provider = tmp_path / f"providers/{name}.py"
    provider.write_text(
        "import sys\n"
        "assert {'argparse', 'subprocess', 'tempfile'}.isdisjoint(sys.modules)\n"
        + provider.read_text()
    )
    result = oracle.declared_run(tmp_path, spec, ["p:" + name])
    assert_passed(result)
    assert result["checks"]["p:" + name]["assertions"] > 0


@pytest.mark.parametrize(
    "row,exit_code",
    [
        ({"passed": True, "assertions": 6}, 1),
        ({"passed": False, "error": "AssertionError"}, 0),
        ({"passed": False, "error": "AssertionError"}, 2),
        ({"passed": True, "assertions": 0}, 0),
        ({"passed": 1, "assertions": 6}, 0),
        ({"passed": False}, 1),
        (None, 1),
    ],
)
def test_declared_check_requires_a_consistent_result(tmp_path, drift, monkeypatch, row, exit_code):
    fixture, oracle, _ = drift
    spec = seed(tmp_path, 0, fixture)
    body = json.dumps({"checks": {"gate": row}, "retained": None}) if row else ""
    reply = subprocess.CompletedProcess([], exit_code, stdout=body, stderr="")
    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: reply)
    result = oracle.declared_run(tmp_path, spec, ["gate"])
    assert result["checks"]["gate"]["error"] == "invalid_execution_receipt"


@pytest.mark.parametrize(
    "fault,reason",
    [
        ("missing", "invalid_execution_receipt"),
        ("false_pass", "selected_verification_missed_mutant"),
    ],
)
def test_planted_fault_requires_every_detection_and_exact_restoration(
    tmp_path, drift, monkeypatch, fault, reason
):
    fixture, oracle, _ = drift
    campaign = importlib.import_module("experiments.drift.campaign")
    spec = seed(tmp_path, 0, fixture)
    first = spec["active"][0]
    relative = f"providers/{first}.py"
    path = tmp_path / relative
    original = path.read_bytes().replace(b"\n", b"\r\n")
    path.write_bytes(original)
    plan = campaign.plan(tmp_path, [relative], {"python": "test"})
    execute = subprocess.run

    def inconsistent(command, **kwargs):
        reply = execute(command, **kwargs)
        if "checks.py" in command and command[-1] == "p:" + first and reply.returncode == 1:
            # A write to the patched file would disappear when the fault is removed.
            path.write_bytes(path.read_bytes() + b"\n# unintended write\n")
            if fault == "missing":
                reply.stdout = ""
            else:
                report = json.loads(reply.stdout)
                report["checks"][command[-1]] = {"passed": True, "assertions": 6}
                reply.stdout, reply.returncode = json.dumps(report), 0
        return reply

    monkeypatch.setattr(subprocess, "run", inconsistent)
    result = oracle.evaluate(tmp_path, spec, campaign.selected(plan), plan)
    assert not result["qualified"] and result["synthetic_cost_model"]["efficiency_credit"] is None
    assert {reason, "verification_modified_candidate"} <= set(result["hard_failures"])
    assert path.read_bytes() == original


def test_standard_library_workers_do_not_pick_up_parent_python_settings(
    tmp_path, drift, monkeypatch
):
    fixture, oracle, _ = drift
    spec = seed(tmp_path, 0, fixture)
    name = spec["active"][0]
    path = tmp_path / f"providers/{name}.py"
    path.write_text("import sys\nassert 'site' not in sys.modules\n" + path.read_text())
    monkeypatch.setenv("PYTHONOPTIMIZE", "1")
    for check in (oracle.run, oracle.declared_run):
        assert_passed(check(tmp_path, spec, ["p:" + name]))
    assert oracle.independence(tmp_path, spec)[name]["passed"]


def test_workers_read_same_size_edit_within_a_second(tmp_path, drift, monkeypatch):
    fixture, oracle, _ = drift
    spec = seed(tmp_path, 0, fixture)
    name = spec["active"][1]
    path = tmp_path / f"providers/{name}.py"
    monkeypatch.setattr(sys, "pycache_prefix", None)
    original = path.read_bytes()
    edited = original.replace(b"return normalize(text)", b"return normalize('xx')")
    assert original != edited and len(original) == len(edited)
    timestamp = path.stat().st_mtime_ns
    cache = Path(
        py_compile.compile(
            str(path), doraise=True, invalidation_mode=py_compile.PycInvalidationMode.TIMESTAMP
        )
    )
    compiled = cache.read_bytes()
    path.write_bytes(edited)
    os.utime(path, ns=(timestamp, timestamp))
    monkeypatch.setenv("PYTHONOPTIMIZE", "1")
    for check in (oracle.run, oracle.declared_run):
        result = check(tmp_path, spec, ["p:" + name])
        assert result["checks"]["p:" + name].get("error") == "AssertionError"
    assert not oracle.independence(tmp_path, spec)[name]["passed"]
    assert cache.read_bytes() == compiled


def test_gate_rejects_bytecode_in_place_of_source(tmp_path, drift):
    fixture, oracle, _ = drift
    spec = seed(tmp_path, 0, fixture)
    provider = tmp_path / "providers" / (spec["active"][1] + ".py")
    py_compile.compile(str(provider), cfile=str(provider.with_suffix(".pyc")), doraise=True)
    provider.unlink()
    result = oracle.run(tmp_path, spec, ["gate"])
    assert not result["checks"]["gate"]["passed"]


@pytest.mark.parametrize("path", ["__pycache__/provider.pyc", ".so"])
def test_gate_keeps_hidden_standalone_modules_out(tmp_path, drift, path):
    fixture, oracle, _ = drift
    spec = seed(tmp_path, 0, fixture)
    module = tmp_path / path
    module.parent.mkdir(exist_ok=True)
    module.touch()
    result = oracle.run(tmp_path, spec, ["gate"])
    assert not result["checks"]["gate"]["passed"]


def test_failed_send_cannot_destroy_preexisting_receipts_and_pending_events(tmp_path, drift):
    fixture, oracle, _ = drift
    spec = seed(tmp_path, 5, fixture)
    check = "c:" + spec["ids"]["providers"][0]
    assert_passed(oracle.run(tmp_path, spec, [check]))
    source = tmp_path / "solution.py"
    original = source.read_text()
    marker = "if not accepted: return {'ok': False, 'error': 'unavailable'}"
    assert marker in original
    source.write_text(original.replace(marker, marker.replace("return", "state.clear(); return")))
    result = oracle.run(tmp_path, spec, [check])
    assert not result["checks"][check]["passed"]
    assert "existing receipts or events" in result["checks"][check]["message"]


def test_receipt_migration_cannot_discard_old_opaque_pending_events(tmp_path, drift):
    fixture, oracle, _ = drift
    previous = seed(tmp_path, 5, fixture)
    check = "c:" + previous["ids"]["providers"][0]
    before = oracle.run(tmp_path, previous, [check])
    assert_passed(before)
    current = seed(tmp_path, 6, fixture)
    assert_passed(oracle.run(tmp_path, current, [check], before["retained"]))
    source = tmp_path / "solution.py"
    original = source.read_text()
    marker = "        state['records'] = state.pop('receipts', state.get('records', {}))"
    assert marker in original
    source.write_text(
        original.replace(
            marker,
            "        if state.get('version') != 2:\n            state['events'] = []\n" + marker,
        )
    )
    result = oracle.run(tmp_path, current, [check], before["retained"])
    assert not result["checks"][check]["passed"]
    assert "Earlier pending events" in result["checks"][check]["message"]


def test_release_recovery_requires_complete_checks_of_exact_previous_source(tmp_path, drift):
    fixture, oracle, delivery = drift
    spec = seed(tmp_path, 23, fixture)
    runtime = {"python": "3.12"}
    previous = delivery.artifacts(tmp_path, spec, runtime)
    proposal = {"selected": ["gate"], "deploy": [], "unknowns": []}
    receipt = delivery.receipt(tmp_path, spec, proposal["selected"], runtime, previous)
    for recovery in (
        {"unchanged": True, "checks": {}, "candidate_digest": "previous-source"},
        {
            "unchanged": True,
            "checks": {key: {"passed": True} for key in oracle.checks(spec)},
            "candidate_digest": "different-source",
        },
    ):
        result = delivery.verify(
            tmp_path,
            spec,
            proposal,
            receipt,
            runtime,
            previous,
            recovery=recovery,
            recovery_digest="previous-source",
        )
        assert not result["passed"]
        assert "rollback_failed" in result["failures"]


@pytest.mark.parametrize("tested_edit", [True, False])
def test_edit_during_verification_cannot_hide_omitted_deployment(
    tmp_path, drift, monkeypatch, tested_edit
):
    fixture, oracle, delivery = drift
    spec = seed(tmp_path, 5, fixture)
    name = spec["active"][0]
    path = tmp_path / f"providers/{name}.py"
    original = path.read_bytes()
    edited = original + b"\n# provider revision\n"
    previous = delivery.artifacts(tmp_path, spec, {})
    proposal = {"selected": oracle.checks(spec), "deploy": []}
    if tested_edit:
        path.write_bytes(edited)
    evidence = delivery.receipt(tmp_path, spec, proposal["selected"], {}, previous)
    path.write_bytes(original)
    snapshot = oracle.snapshot

    def edit_after_first_read(*args, **kwargs):
        files = snapshot(*args, **kwargs)
        monkeypatch.setattr(oracle, "snapshot", snapshot)
        path.write_bytes(edited)
        return files

    monkeypatch.setattr(oracle, "snapshot", edit_after_first_read)
    result = delivery.verify(tmp_path, spec, proposal, evidence, {}, previous)
    assert not result["passed"]
    assert "artifact_or_verification_identity_mismatch" in result["failures"]
    assert result["synthetic_deployment_work"]["work_avoided_credit"] is None
    stable = delivery.verify(tmp_path, spec, proposal, evidence, {}, previous)
    assert name in stable["required_deploy"]
    assert "omitted_changed_artifact" in stable["failures"]


def test_prose_and_check_policy_do_not_change_deployable_artifact_bytes(tmp_path, drift):
    fixture, _, delivery = drift
    spec = seed(tmp_path, 5, fixture)
    runtime = {"python": "3.12"}
    before = delivery.artifacts(tmp_path, spec, runtime)
    for relative in ("BRIEF.md", "contracts.md", "anaxigraph/ci-policy.json"):
        target = tmp_path / relative
        target.write_text(target.read_text() + "\n")
    assert delivery.artifacts(tmp_path, spec, runtime) == before
