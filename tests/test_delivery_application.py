"""CI declarations guide real checkout changes without running project commands."""

from __future__ import annotations

import importlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from test_workflows import answer

from anaxigraph.application import Application, delivery
from anaxigraph.workflows.engine import WorkflowRunner

# The retired declared-input planner lives with the experiments that qualified it.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
planning = importlib.import_module("experiments.declared_ci.planning")


def write(root, path, text):
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text)


@pytest.fixture
def application(tmp_path):
    root = tmp_path / "checkout"
    root.mkdir()
    for path, text in {
        "payments/charge.py": "def calculate(amount):\n    return amount + 1\n",
        "payments/api.py": "def charge(amount: int) -> int:\n    return amount\n",
        "payments/obsolete.py": "def old():\n    return None\n",
        "checkout/client.py": "from payments.api import charge\ndef buy():\n    return charge(1)\n",
        "kitchen/fan.py": "def speed():\n    return 1\n",
        "tests/test_contracts.py": "def test_contract():\n    assert True\n",
        "scripts/ci.sh": "#!/bin/sh\necho check\n",
        "uv.lock": "version = 1\n",
        ".github/workflows/checks.yml": "jobs:\n  checks:\n    steps:\n      - run: sh scripts/ci.sh\n",
        ".github/workflows/release.yml": "jobs:\n  release:\n    steps:\n      - run: echo release\n",
        ".gitignore": ".anaxigraph-v2/\nanaxigraph/record.json\n",
    }.items():
        write(root, path, text)
    policy = {
        "version": 1,
        "targets": [
            {
                "id": "payments",
                "command": "touch SHOULD_NOT_EXECUTE",
                "inputs": ["payments/**"],
                "needs": ["contracts"],
                "estimated_seconds": 15,
                "cache": True,
            },
            {
                "id": "contracts",
                "command": "pytest tests/test_contracts.py",
                "inputs": ["tests/test_contracts.py"],
                "estimated_seconds": 1,
                "cache": True,
            },
            {
                "id": "public-api",
                "command": "python -m build",
                "inputs": ["payments/api.py"],
                "cadence": "release",
                "kind": "build",
                "estimated_seconds": 2,
                "cache": True,
            },
            {
                "id": "checkout",
                "command": "pytest checkout",
                "inputs": ["checkout/**"],
                "consumes": ["public-api"],
                "estimated_seconds": 3,
                "cache": True,
            },
            {"id": "kitchen", "command": "pytest kitchen", "inputs": ["kitchen/**"]},
            {
                "id": "full",
                "command": "pytest",
                "inputs": ["payments/**", "checkout/**", "kitchen/**", "tests/**"],
                "cadence": "scheduled",
            },
        ],
        "fallback": ["full"],
        "shared_inputs": ["uv.lock", "anaxigraph/ci-policy.json"],
    }
    write(root, planning.POLICY_PATH, json.dumps(policy))
    app = Application(root)
    app.scan()
    return app


def selected(result):
    return {item["id"] for item in result["selected_targets"]}


def git(root, *args):
    return subprocess.run(
        ["git", "-C", str(root), *args], check=True, capture_output=True, text=True
    ).stdout.strip()


def test_declared_payment_plan_is_narrow_but_requires_selection_evidence(application):
    plan = planning.plan(
        application, changed_paths=["payments/charge.py"], runtime_context={"python": "3.12"}
    )
    assert selected(plan) == {"contracts", "payments"}
    assert plan["layers"] == [["contracts"], ["payments"]]
    assert plan["critical_path_seconds"] == 16
    assert plan["comparison"]["basis"] == "caller-supplied-paths"
    assert plan["comparison"]["completeness"] == "caller-reported"
    assert not plan["execution_ready"] and not plan["checks_executed"]
    assert plan["selection_evidence"]["status"] == "not_supplied"
    assert all(item["cache_eligible"] for item in plan["selected_targets"])
    assert not (application.root / "SHOULD_NOT_EXECUTE").exists()


def test_declared_public_contract_widens_to_its_consumers_not_other_components(application):
    plan = planning.plan(application, changed_paths=["payments/api.py"])
    assert selected(plan) == {"contracts", "payments", "public-api", "checkout"}
    assert plan["layers"].index(["contracts", "public-api"]) == 0
    assert not plan["checks_executed"]


def test_shared_toolchain_change_expands_change_checks_with_periodic_checks_retained(application):
    plan = planning.plan(application, changed_paths=["uv.lock"])
    assert selected(plan) == {"payments", "contracts", "checkout", "kitchen", "public-api"}
    assert plan["reevaluation_required"]
    assert "full" in plan["retained_periodic"]
    assert not plan["checks_executed"]


def test_missing_and_invalid_policy_are_explicit_and_advisory_preserves_unknown(application):
    policy = application.root / planning.POLICY_PATH
    policy.unlink()
    application.scan()
    result = planning.plan(application)
    assert result["status"] == "not_configured"
    assert not result["execution_ready"] and not result["checks_executed"]
    write(application.root, planning.POLICY_PATH, '{"version": 1, "targets": []}')
    application.scan()
    with pytest.raises(ValueError, match="Invalid CI policy"):
        planning.plan(application, changed_paths=["payments/charge.py"])
    result = planning.advisory(application, changed_paths=["payments/charge.py"])
    assert result["status"] == "unresolved" and "Invalid CI policy" in result["reason"]
    assert not result["execution_ready"] and not result["checks_executed"]


def test_ci_comparison_requires_a_pin_and_does_not_drift_after_repeated_scans(application):
    path = application.root / "payments/charge.py"
    path.write_text(path.read_text().replace("+ 1", "+ 2"))
    application.scan()
    with pytest.raises(ValueError, match="explicit base, pinned task baseline"):
        planning.plan(application)
    unpinned = application.validate_change()
    assert unpinned["baseline_basis"] == "previous-scan"
    # Validation answers from recorded test runs, not from the declared planner.
    assert "ci_plan" not in unpinned and unpinned["tests"]["status"] == "no_record"
    baseline = application.prepare_change("change payment calculation")["baseline_id"]
    path.write_text(path.read_text().replace("+ 2", "+ 3"))
    application.scan()
    write(application.root, "kitchen/fan.py", "def speed():\n    return 2\n")
    application.scan()
    result = planning.plan(application)
    assert result["changed_paths"] == ["kitchen/fan.py", "payments/charge.py"]
    assert result["comparison"] == {
        "basis": "pinned-change-baseline",
        "base_snapshot_id": baseline,
    }
    explicit = planning.plan(application, base_snapshot_id=baseline)
    assert explicit["changed_paths"] == result["changed_paths"]
    assert explicit["comparison"]["basis"] == "explicit-snapshot"


def test_the_declared_plan_is_available_on_request_but_not_pushed_into_agent_replies(application):
    proposed = application.assess_plan("improve payment calculation", ["payments/charge.py"])
    assert "proposed_ci_plan" not in proposed
    baseline = proposed["baseline_id"]
    write(application.root, "payments/charge.py", "def calculate(amount):\n    return amount + 2\n")
    planned = planning.plan(application)
    assert selected(planned) == {"payments", "contracts"}
    assert planned["comparison"]["base_snapshot_id"] == baseline
    assert not planned["checks_executed"]


def test_task_brief_includes_specific_saved_ci_advice_without_a_ci_keyword(application):
    request = application.analysis_request("delivery")
    result = answer(request)
    identity = request["packet"]["pipeline_ids"][0]
    result["assessments"][0]["outcome"] = "finding"
    result["recommendations"] = [
        {
            "pipeline_ids": [identity],
            "priority": 2,
            "title": "Publish component-owned verification commands",
            "bottleneck": "The captured command invokes an opaque script without declared job inputs.",
            "fast_path": ["Use the declared payment implementation and contract checks."],
            "broaden_when": ["Public payment contract or shared toolchain changes."],
            "cache_strategy": ["Include task inputs and runtime in fingerprints."],
            "parallelism": ["Run independent component checks concurrently."],
            "deployment_checks": ["Retain consumer compatibility checks before deployment."],
            "retain_checks": ["Keep the scheduled full suite."],
            "next_steps": ["Measure the declared payment checks in the existing CI job."],
            "evidence": [{"path": identity, "line": 1}],
            "uncertainty": ["No CI checks were executed for this synthetic review."],
        }
    ]
    application.submit_analysis(request["request_id"], result)
    brief = application.prepare_change("adjust payment rounding")
    advice = brief["delivery"]
    assert advice["status"] == "compatible_design_review"
    assert advice["suggestions"][0]["title"] == result["recommendations"][0]["title"]
    assert advice["suggestions"][0]["next_step"] == result["recommendations"][0]["next_steps"][0]
    assert advice["suggestions"][0]["expand"] == "review:" + request["request_id"]
    assert "no checks were executed" in advice["basis"]


def test_explicit_git_base_includes_deletions_untracked_and_unindexed_tracked_files(application):
    root = application.root
    (root / "opaque.bin").write_bytes(b"\0old")
    git(root, "init", "-q")
    git(root, "config", "user.email", "fixture@example.test")
    git(root, "config", "user.name", "Fixture")
    git(root, "add", ".")
    git(root, "commit", "-qm", "baseline")
    base = git(root, "rev-parse", "HEAD")
    (root / "payments/obsolete.py").unlink()
    write(root, "payments/fresh.py", "def fresh():\n    return 1\n")
    (root / "opaque.bin").write_bytes(b"\0new")
    application.scan()
    result = planning.plan(application, base_ref="HEAD")
    assert result["changed_paths"] == [
        "opaque.bin",
        "payments/fresh.py",
        "payments/obsolete.py",
    ]
    assert result["comparison"]["base_commit"] == base
    assert result["status"] == "selection_review_required"
    assert result["uncovered_paths"] == ["opaque.bin"]
    assert "full" in selected(result) and not result["execution_ready"]


def test_ambiguous_or_invalid_comparison_and_unscanned_changes_fail_without_execution(application):
    with pytest.raises(ValueError, match="Select one CI comparison"):
        planning.plan(application, base_ref="HEAD", changed_paths=[])
    with pytest.raises(ValueError, match="local Git revision"):
        planning.plan(application, base_ref="--output=SHOULD_NOT_EXECUTE")
    write(application.root, "payments/charge.py", "raise RuntimeError('never execute source')\n")
    # An edit nobody scanned is planned for as it is, and still nothing is executed.
    planned = planning.plan(application, changed_paths=["payments/charge.py"])
    assert planned["candidate_snapshot_id"] == application.indexer.snapshot().id
    assert "payments" in {item["id"] for item in planned["selected_targets"]}
    assert not (application.root / "SHOULD_NOT_EXECUTE").exists()


def test_root_and_filtered_reviews_survive_portable_clone_with_explicit_coverage(
    application, tmp_path
):
    root_request = application.analysis_request("delivery")
    application.submit_analysis(root_request["request_id"], answer(root_request))
    paths = [".github/workflows/checks.yml"]
    filtered = application.analysis_request("delivery", pipeline_paths=paths)
    application.submit_analysis(filtered["request_id"], answer(filtered))
    before = delivery.advice(application, application._current())
    assert before["scope_status"] == "filtered" and before["pipeline_paths"] == paths
    assert before["coverage"]["pipeline_ids_total"] == len(paths)
    application.export_record()
    root = tmp_path / "another-machine" / "checkout"
    shutil.copytree(application.root, root, ignore=shutil.ignore_patterns(".anaxigraph-v2", ".git"))
    cloned = Application(root)
    imported = cloned.scan()["portable_import"]
    assert imported["analyses_imported"] == 2
    rows = cloned.store.reviews(str(root), "delivery", include_requests=False)
    assert {tuple(row["result"]["request_options"]["pipeline_paths"] or []) for row in rows} == {
        (),
        tuple(paths),
    }
    assert all(row["result"]["delivery_coverage"]["pipeline_ids"] for row in rows)
    assert all(row["result"]["provenance"]["source_snapshot"] for row in rows)


def test_filtered_ci_scope_stays_compact_and_exposes_preview_limits(application):
    paths = [f".github/workflows/{number:02}-{'component' * 16}.yml" for number in range(16)]
    for path in paths:
        write(application.root, path, "jobs:\n  check:\n    steps:\n      - run: echo test\n")
    application.scan()
    request = application.analysis_request("delivery", pipeline_paths=paths)
    application.submit_analysis(request["request_id"], answer(request))
    advice = application.prepare_change("adjust payment rounding")["delivery"]
    assert advice["scope_status"] == "filtered"
    assert advice["pipeline_paths"] == paths[:3]
    assert advice["pipeline_paths_total"] == 16 and advice["pipeline_paths_truncated"]
    assert advice["coverage"]["pipeline_ids_total"] == 16
    assert set(advice["coverage"]) == {"partial_evidence", "pipeline_ids_total", "pipelines_total"}
    assert len(json.dumps(advice).encode()) < 1500


def test_ci_design_review_reuses_body_only_edit_without_another_model_call(application):
    calls = []

    def provider(request, *_args, **_kwargs):
        calls.append(request["kind"])
        return answer(request)

    runner = WorkflowRunner(application, provider)
    first = runner.start("ci", background=False)
    assert first["status"] == "completed", first
    path = application.root / "payments/charge.py"
    path.write_text(path.read_text().replace("+ 1", "+ 2"))
    application.scan()
    second = runner.start("ci", background=False)
    assert second["status"] == "completed" and second["reused_batches"] == 1, second
    assert calls == ["delivery"]
    assert (
        delivery.advice(application, application._current())["status"] == "compatible_design_review"
    )


@pytest.mark.parametrize("path", [".github/workflows/checks.yml", "scripts/ci.sh"])
def test_ci_declaration_and_script_changes_invalidate_saved_design_review(application, path):
    calls = []

    def provider(request, *_args, **_kwargs):
        calls.append(request["kind"])
        return answer(request)

    runner = WorkflowRunner(application, provider)
    assert runner.start("ci", background=False)["status"] == "completed"
    target = application.root / path
    target.write_text(target.read_text() + "\n# changed declaration or script\n")
    application.scan()
    assert delivery.advice(application, application._current())["status"] == "stale"
    result = runner.start("ci", background=False)
    assert result["status"] == "completed", result
    assert result["reused_batches"] == 0 and calls == ["delivery", "delivery"]


def test_advisory_maps_a_never_scanned_checkout_and_does_not_suggest_success(tmp_path):
    application = Application(tmp_path)
    result = planning.advisory(application, changed_paths=["service.py"])
    assert result["status"] == "not_configured"
    assert not result["execution_ready"] and not result["checks_executed"]
    assert application.status()["snapshot"] is not None


@pytest.mark.parametrize(
    "package",
    ['{"scripts": {"login-hidden123": "MODE=hidden123 npm test"}}', "[" * 2000 + "]" * 2000],
    ids=["redaction", "nesting"],
)
def test_package_script_limits_survive_the_whole_review_request(application, package):
    write(application.root, "package.json", package)
    request = application.analysis_request("delivery")
    assert "hidden123" not in json.dumps(request)
    identity = request["request_id"]
    application.submit_analysis(identity, answer(request))
    review = application.analysis_reconcile("delivery", [identity])
    assert review["scope_status"] == "partial_evidence"
    assert review["capture_coverage"]["package_scripts_partial"]


def test_saved_ci_scope_comes_from_matching_inputs_even_with_old_coverage(application):
    path = ".github/workflows/checks.yml"
    write(
        application.root,
        path,
        "jobs:\n  checks:\n    steps:\n      - run: MODE=hidden123 npm test\n",
    )
    request = application.analysis_request("delivery", pipeline_paths=[path])
    identity = request["request_id"]
    application.submit_analysis(identity, answer(request))
    row = application.store.get_review(str(application.root), identity, "delivery")
    stale = {"pipeline_ids": [path], "partial_evidence": False}
    application.store.save_review(
        str(application.root),
        row["snapshot_id"],
        identity,
        "delivery",
        row["result"] | {"delivery_coverage": stale},
    )
    advice = application.prepare_change("check the runner")["delivery"]
    assert advice["scope_status"] == "filtered"
    assert advice["coverage"]["partial_evidence"]
    summary = application.analysis_reconcile("delivery", [identity])
    assert summary["scope_status"] == "partial_evidence"
    assert summary["capture_coverage"]["incomplete_declarations"] == [path]
    inspected = application.inspect("review:" + identity)["entity"]["data"]
    assert inspected["result"]["delivery_coverage"] == summary["capture_coverage"]


@pytest.mark.parametrize("missing", [True, False], ids=["missing", "incorrect"])
def test_transferred_ci_review_rebuilds_coverage_and_repairs_the_record(
    application, tmp_path, missing
):
    path = ".github/workflows/checks.yml"
    write(application.root, path, "jobs:\n  checks:\n    steps:\n      - uses: ./missing\n")
    calls = []

    def provider(request, *_args, **_kwargs):
        calls.append(request["kind"])
        return answer(request)

    first = WorkflowRunner(application, provider).start("ci", background=False)
    assert first["status"] == "completed", first
    application.export_record()
    root = tmp_path / "clone"
    shutil.copytree(application.root, root, ignore=shutil.ignore_patterns(".anaxigraph-v2", ".git"))
    target = root / "anaxigraph/record.json"
    record = json.loads(target.read_text())
    original = record["analyses"][0]
    body = original["body"]
    captured = body.pop("delivery_coverage")
    if not missing:
        body["delivery_coverage"] = captured | {
            "partial_evidence": False,
            "incomplete_declarations": [],
        }
    target.write_text(json.dumps(record))

    clone = Application(root)
    assert clone.scan()["portable_import"]["analyses_imported"] == 1
    (row,) = clone.store.reviews(str(root), "delivery", include_requests=False)
    assert row["result"]["delivery_coverage"]["partial_evidence"]
    assert row["result"]["provenance"]["original_id"] == original["id"]
    advice = clone.prepare_change("check the runner")["delivery"]
    assert advice["scope_status"] == "partial_evidence"
    summary = clone.analysis_reconcile("delivery", [row["id"]])
    assert summary["capture_coverage"]["incomplete_declarations"] == [path]
    reused = WorkflowRunner(clone, provider).start("ci", background=False)
    assert reused["reused_batches"] == 1 and calls == ["delivery"]
    clone.export_record()
    exported = json.loads(target.read_text())["analyses"][0]
    assert exported == original | {"body": body | {"delivery_coverage": captured}}
    assert Application(root).export_record()["changed"] is False


def test_filtered_ci_review_warns_about_gaps_before_suggestions_on_every_surface(application):
    path = ".github/workflows/checks.yml"
    write(
        application.root,
        path,
        "jobs:\n  checks:\n    steps:\n      - run: MODE=hidden123 npm test\n",
    )
    request = application.analysis_request("delivery", pipeline_paths=[path])
    identity = request["request_id"]
    application.submit_analysis(identity, answer(request))
    note = application.analysis_reconcile("delivery", [identity])["coverage_note"]
    assert "Filtered" in note and "Partial evidence" in note and f"{path}:4" in note
    assert "hidden123" not in note
    assert application.reviews("delivery")["items"][0]["coverage_note"] == note
    record = application.inspect("review:" + identity)["entity"]["data"]
    assert record["coverage_note"] == note
    assert "coverage_note" not in record["result"]
    prepared = application.prepare_change("modify the runner")["delivery"]
    assert prepared["coverage_note"] == note
    assert prepared["scope_status"] == "filtered"
    write(application.root, path, "jobs:\n  checks:\n    steps:\n      - run: npm test\n")
    stale = application.prepare_change("modify the runner")["delivery"]
    assert stale["status"] == "stale" and not stale.get("coverage_note")
    assert not stale["suggestions"]
    assert not application.reviews("delivery")["items"][0].get("coverage_note")


def test_ci_review_locates_a_script_beyond_the_limit_even_with_an_incomplete_step(application):
    path = ".github/workflows/checks.yml"
    commands = "jobs:\n  checks:\n    steps:\n      - run: MODE=hidden123 npm test\n"
    for i in range(9):
        script = f"jobs/check_{i}.py"
        write(application.root, script, "raise RuntimeError('never run')\n")
        commands += f"      - run: python {script}\n"
    write(application.root, path, commands)
    request = application.analysis_request("delivery", pipeline_paths=[path])
    identity = request["request_id"]
    application.submit_analysis(identity, answer(request))
    summary = application.analysis_reconcile("delivery", [identity])
    note = summary["coverage_note"]
    assert f"{path}:4" in note and "jobs/check_8.py" in note
    assert "hidden123" not in note and "never run" not in note
    assert summary["capture_coverage"]["first_omitted_script"] == "jobs/check_8.py"
    assert application.prepare_change("review pipeline")["delivery"]["coverage_note"] == note


def test_hidden_configuration_file_contents_stay_out_of_the_whole_ci_request(application):
    write(application.root, "scripts/ci.sh", "CONFIG=local.json python checks.py\n")
    write(application.root, "local.json", '{"value": "private marker"}')
    write(application.root, "checks.py", "import secret_settings\nimport visible\n")
    write(application.root, "secret_settings.py", "value = 'private marker'\n")
    write(application.root, "visible.py", "raise RuntimeError('visible marker')\n")
    request = json.dumps(application.analysis_request("delivery"))
    assert "private marker" not in request
    assert "visible marker" in request


def test_review_keeps_the_module_gaps_and_invalidates_on_helper_edit(application, tmp_path):
    root = application.root
    write(root, "scripts/ci.sh", "python -m jobs.verify\npython -m tool_from_runner\n")
    write(root, "jobs/verify.py", "from . import totals\nfrom . import secret_settings\n")
    write(root, "jobs/totals.py", "raise AssertionError('unpaid invoice')\n")
    write(root, "jobs/secret_settings.py", "value = 'private marker'\n")
    request = application.analysis_request("delivery")
    assert "private marker" not in json.dumps(request)
    assert "unpaid invoice" in json.dumps(request)
    application.submit_analysis(request["request_id"], answer(request))
    application.export_record()
    other = tmp_path / "clone"
    shutil.copytree(root, other, ignore=shutil.ignore_patterns(".anaxigraph-v2", ".git"))
    clone = Application(other)
    assert clone.scan()["portable_import"]["analyses_imported"] == 1
    review = clone.reviews("delivery")["items"][0]
    assert "Python module tool_from_runner" in review["coverage_note"]
    summary = clone.analysis_reconcile("delivery", [review["id"]])
    assert summary["capture_coverage"]["unresolved_modules"] == ["tool_from_runner"]
    write(other, "jobs/totals.py", "assert True\n")
    assert clone.prepare_change("repair the CI check")["delivery"]["status"] == "stale"
