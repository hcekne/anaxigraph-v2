"""Rejected model output is repairable; local failures never buy a stronger retry."""

from __future__ import annotations

import copy
import json
import os
import sqlite3
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from test_workflows import answer, app

from anaxigraph.analysis import packets, validation
from anaxigraph.application import Application
from anaxigraph.workflows import engine
from anaxigraph.workflows.engine import WorkflowRunner

BRIEF = ("functional_summary", "functional_requirements", "functional_coverage")
MAPPING = {"workers": 1, "stages": {"annotate": {"provider": "codex", "model": "fixture"}}}


def test_final_progress_write_failure_releases_the_worker(tmp_path, monkeypatch):
    calls = []

    def provider(request, *_args, **_kwargs):
        calls.append(request["packet"]["modules"][0]["id"])
        return answer(request)

    runner = WorkflowRunner(app(tmp_path, count=1), provider)
    replace = Path.replace

    def lose_final_write(source, target):
        if source.parent == runner.directory and "finished_at" in json.loads(source.read_bytes()):
            raise OSError("Synthetic progress write failure")
        return replace(source, target)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "replace", lose_final_write)
        with pytest.raises(OSError, match="Synthetic progress write failure"):
            runner.start("mapping", MAPPING, background=False)
    assert not list(runner.directory.glob("*.tmp"))
    fresh = WorkflowRunner(Application(tmp_path), provider)
    (stopped,) = fresh.status()["items"]
    assert stopped["status"] == "interrupted"
    assert stopped["completed_batches"] == 1
    assert fresh.resume(stopped["run_id"], background=False)["status"] == "completed"
    assert calls == ["module:unit0.py"]


def test_worker_start_fails_without_leaving_a_phantom_queue(tmp_path, monkeypatch):
    runner = WorkflowRunner(app(tmp_path, count=1), lambda request, *_a, **_k: answer(request))

    def unavailable(_thread):
        raise RuntimeError("Cannot start another thread")

    with monkeypatch.context() as patch:
        patch.setattr(threading.Thread, "start", unavailable)
        with pytest.raises(RuntimeError, match="Cannot start another thread"):
            runner.start("mapping", MAPPING)
    (stopped,) = runner.status()["items"]
    assert stopped["status"] == "interrupted"
    result = runner.resume(stopped["run_id"], background=False)
    assert result["status"] == "completed" and result["completed_batches"] == 1


def test_second_client_cannot_take_over_a_queued_workflow(tmp_path, monkeypatch):
    runner = WorkflowRunner(app(tmp_path, count=1), lambda request, *_a, **_k: answer(request))
    queued = []
    with monkeypatch.context() as patch:
        patch.setattr(threading.Thread, "start", lambda thread: queued.append(thread))
        first = runner.start("mapping", MAPPING)
        assert first["status"] == "queued" and len(queued) == 1
        run_id = first["run_id"]
        progress = runner._path(run_id)
        before = progress.read_bytes()
        other = WorkflowRunner(Application(tmp_path), runner.provider)
        with pytest.raises(ValueError, match="already running"):
            other.resume(run_id)
        with pytest.raises(ValueError, match="already running"):
            other.start("mapping", MAPPING)
        assert progress.read_bytes() == before and len(queued) == 1
    queued[0].run()
    assert other.status(run_id)["status"] == "completed"


def test_cannot_reset_an_older_run_while_another_worker_is_busy(tmp_path):
    started, release = threading.Event(), threading.Event()
    calls = []

    def provider(request, *_args, **_kwargs):
        calls.append(request["packet"]["modules"][0]["id"])
        if len(calls) == 1:
            raise ValueError("Synthetic failure")
        started.set()
        assert release.wait(15)
        return answer(request)

    runner = WorkflowRunner(app(tmp_path, count=1), provider)
    first = runner.start("mapping", MAPPING, background=False)
    assert first["status"] == "failed"
    old = runner._path(first["run_id"])
    before = old.read_bytes()
    second = runner.start("mapping", MAPPING)
    worker = engine._RUNNING[(str(tmp_path), second["run_id"])]
    try:
        assert started.wait(10)
        other = WorkflowRunner(Application(tmp_path), provider)
        with pytest.raises(ValueError, match="already running"):
            other.resume(first["run_id"], background=False)
        assert old.read_bytes() == before
    finally:
        release.set()
        worker.join(15)
    assert runner.status(second["run_id"])["status"] == "completed"
    assert len(calls) == 2


def _interrupt_after_save(root):
    application = app(root, count=3)
    submit = application.submit_analysis

    def interrupt(request_id, result):
        accepted = submit(request_id, result)
        if result["annotations"][0]["node_id"] == "module:unit1.py":
            os._exit(75)  # Stop the disposable worker before it updates its progress file.
        return accepted

    application.submit_analysis = interrupt
    runner = WorkflowRunner(application, lambda request, *_args, **_kwargs: answer(request))
    runner.start("mapping", MAPPING, background=False)


def test_restart_reuses_analysis_saved_before_worker_exit(tmp_path):
    child = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys\nfrom pathlib import Path\n"
            "from test_workflow_recovery import _interrupt_after_save\n"
            "_interrupt_after_save(Path(sys.argv[1]))",
            tmp_path,
        ],
        cwd=Path(__file__).parent,
        env={"PATH": os.environ["PATH"], "PYTHONPATH": str(Path(__file__).parents[1] / "src")},
        timeout=30,
    )
    assert child.returncode == 75
    calls = []

    def provider(request, *_args, **_kwargs):
        calls.append(request["packet"]["modules"][0]["id"])
        return answer(request)

    application = Application(tmp_path)
    runner = WorkflowRunner(application, provider)
    (interrupted,) = runner.status()["items"]
    assert interrupted["status"] == "interrupted" and interrupted["completed_batches"] == 1
    assert application.status()["annotations"]["current"] == 2
    for _ in range(2):
        result = runner.resume(interrupted["run_id"], background=False)
        assert result["status"] == "completed" and result["completed_batches"] == 3
        assert result["reused_batches"] == 1
    assert calls == ["module:unit2.py"]
    record = json.loads((tmp_path / "anaxigraph/record.json").read_bytes())
    assert sum(m["status"] == "current" for m in record["modules"]) == 3


@pytest.mark.parametrize("partial", [True, False])
def test_retry_reports_only_its_own_portable_export(tmp_path, monkeypatch, partial):
    application = app(tmp_path, count=2)
    calls = []

    def provider(request, *_args, **_kwargs):
        module = request["packet"]["modules"][0]["id"]
        calls.append(module)
        if partial and len(calls) == 2:
            raise ValueError("Synthetic interruption")
        return answer(request)

    runner = WorkflowRunner(application, provider)
    record = tmp_path / "anaxigraph/record.json"
    before = None
    if partial:
        first = runner.start("mapping", MAPPING, background=False)
        assert first["status"] == "failed" and first["record_exported"]
        assert first["completed_batches"] == 1
        before = record.read_bytes()

    replace = os.replace

    def unavailable(source, target, **kwargs):
        if target == "record.json":
            raise OSError("Synthetic record write failure")
        return replace(source, target, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", unavailable)
        failed = (
            runner.resume(first["run_id"], background=False)
            if partial
            else runner.start("mapping", MAPPING, background=False)
        )
    assert failed["status"] == "failed" and failed["completed_batches"] == 2
    assert failed["export_error"] == "Synthetic record write failure"
    assert (record.read_bytes() if record.exists() else None) == before
    assert failed["record_exported"] is False

    fresh = WorkflowRunner(Application(tmp_path), provider)
    recovered = fresh.resume(failed["run_id"], background=False)
    assert recovered["status"] == "completed" and recovered["record_exported"]
    assert recovered["export_error"] is None
    assert len(json.loads(record.read_bytes())["modules"]) == 2
    assert len(calls) == (3 if partial else 2)


@pytest.mark.parametrize("rescan", [False, True])
def test_source_edit_stops_before_paid_review_or_fallback(tmp_path, rescan):
    application = app(tmp_path, count=1)
    calls = []

    def provider(request, worker, **_kwargs):
        calls.append(worker["model"])
        if len(calls) == 1:
            path = application.root / "unit0.py"
            path.write_text(path.read_text() + "\n# concurrent edit\n")
            if rescan:
                application.scan()
        return answer(request)

    config = {
        "stages": {
            "annotate": {
                "provider": "codex",
                "model": "weak",
                "fallbacks": [{"provider": "codex", "model": "strong"}],
            }
        },
        "review_passes": [{"provider": "codex", "model": "reviewer"}],
    }
    runner = WorkflowRunner(application, provider)
    failed = runner.start("mapping", config, background=False)
    assert failed["status"] == "failed" and calls == ["weak"]
    resumed = runner.resume(failed["run_id"], background=False)
    assert resumed["status"] == "failed" and calls == ["weak"]
    restarted = runner.start("mapping", config, background=False)
    assert restarted["status"] == "completed", restarted
    assert calls == ["weak", "weak", "reviewer"]


@pytest.mark.parametrize("field", BRIEF)
def test_current_fresh_contract_rejects_missing_product_brief_before_save(tmp_path, field):
    application = app(tmp_path, count=1)
    application.scan()
    request = application.analysis_request("annotate")
    application.submit_analysis(request["request_id"], answer(request))
    fresh = application.analysis_request("fresh-eyes")
    result = answer(fresh)
    result.pop(field)
    with pytest.raises(validation.ModelOutputError, match=field):
        application.submit_analysis(fresh["request_id"], result)
    assert application.reviews("fresh-eyes")["total"] == 0


def test_incomplete_subsystem_uses_stronger_output_once_then_reaches_product(tmp_path):
    application = app(tmp_path, count=1)
    calls = []

    def provider(request, worker, **_kwargs):
        result = answer(request)
        if request["kind"] == "fresh-eyes":
            calls.append((request["packet"].get("level", "subsystem"), worker["model"]))
            if worker["model"] == "weak" and request["packet"].get("level") != "product":
                result.pop("functional_coverage")
        return result

    config = {
        "stages": {
            "fresh-eyes": {
                "provider": "codex",
                "model": "weak",
                "fallbacks": [{"provider": "codex", "model": "strong"}],
            }
        }
    }
    result = WorkflowRunner(application, provider).start("fresh-eyes", config, background=False)
    assert result["status"] == "completed", result
    assert calls == [("subsystem", "weak"), ("subsystem", "strong"), ("product", "weak")]
    assert application.reviews("fresh-eyes")["total"] == 2


@pytest.mark.parametrize("resume", [True, False])
@pytest.mark.parametrize("old_schema", [True, False])
def test_legacy_incomplete_saved_child_is_repaired_without_repeating_valid_mapping(
    tmp_path, monkeypatch, resume, old_schema
):
    application = app(tmp_path, count=1)
    original = validation._fresh_eyes
    calls = []

    def provider(request, _worker, **_kwargs):
        calls.append(request["kind"])
        result = answer(request)
        if request["kind"] == "fresh-eyes":
            for field in BRIEF:
                result.pop(field)
        return result

    # Reproduce a result accepted by the former validator, followed by its real
    # failed product construction. Keep its actual persisted request/run state.
    with monkeypatch.context() as legacy:
        if old_schema:
            packet_factory = packets._fresh_packet

            def legacy_packet(*args):
                packet, schema = packet_factory(*args)
                return packet, {key: value for key, value in schema.items() if key not in BRIEF}

            legacy.setattr(packets, "_fresh_packet", legacy_packet)
        else:
            legacy.setattr(
                validation,
                "_fresh_eyes",
                lambda request, result, graph: original(
                    request | {"response_schema": {}}, result, graph
                ),
            )
        runner = WorkflowRunner(application, provider)
        failed = runner.start("fresh-eyes", background=False)
    assert failed["status"] == "failed"
    assert application.reviews("fresh-eyes")["total"] == 1
    assert calls == ["annotate", "fresh-eyes"]
    calls.clear()

    def repaired(request, *_args, **_kwargs):
        calls.append(request["kind"])
        return answer(request)

    runner = WorkflowRunner(application, repaired)
    result = (
        runner.resume(failed["run_id"], background=False)
        if resume
        else runner.start("fresh-eyes", background=False)
    )
    assert result["status"] == "completed", result
    assert calls == ["fresh-eyes", "fresh-eyes"]
    assert application.status()["annotations"]["current"] == 1
    assert application.reviews("fresh-eyes")["total"] == 2
    before = list(calls)
    assert runner.start("fresh-eyes", background=False)["status"] == "completed"
    assert calls == before


@pytest.mark.parametrize("declared", [(), ("functional_summary",), BRIEF[:2]])
def test_old_standalone_three_alternative_protocol_remains_valid(tmp_path, declared):
    application = app(tmp_path, count=1)
    application.scan()
    request = application.analysis_request("annotate")
    application.submit_analysis(request["request_id"], answer(request))
    public = application.analysis_request("fresh-eyes")
    request = application.store.get_review(str(application.root), public["request_id"], "request")[
        "result"
    ]
    result = answer(public)
    for field in BRIEF:
        if field not in declared:
            request["response_schema"].pop(field)
            result.pop(field)
    validation.validate_result(request, result, application._current())
    if declared:
        result.pop(declared[0])
        with pytest.raises(validation.ModelOutputError, match=declared[0]):
            validation.validate_result(request=request, result=result, graph=application._current())


@pytest.mark.parametrize("changed_brief", [False, True])
def test_repaired_child_reuses_only_a_product_for_its_exact_brief(tmp_path, changed_brief):
    application = app(tmp_path, count=1)
    calls = []
    repairing = False

    def provider(request, *_args, **_kwargs):
        calls.append(request["kind"])
        result = answer(request)
        if (
            repairing
            and changed_brief
            and request["kind"] == "fresh-eyes"
            and request["packet"].get("level") != "product"
        ):
            result["functional_requirements"] = ["Deliver a reliable response for each caller."]
        return result

    runner = WorkflowRunner(application, provider)
    first = runner.start("fresh-eyes", background=False)
    assert first["status"] == "completed", first
    path = runner._path(first["run_id"])
    state = json.loads(path.read_text())
    child = next(
        batch
        for batch in state["batches"]
        if batch["kind"] == "fresh-eyes" and "children" not in batch
    )
    row = application.store.get_review(str(tmp_path), child["request_id"], "fresh-eyes")
    row["result"]["result"].pop("functional_coverage")
    application.store.save_review(
        str(tmp_path), row["snapshot_id"], row["id"], "fresh-eyes", row["result"]
    )
    (tmp_path / "anaxigraph/record.json").unlink()
    state["status"] = "failed"
    path.write_text(json.dumps(state))
    calls.clear()
    repairing = True
    repaired = runner.resume(first["run_id"], background=False)
    assert repaired["status"] == "completed", repaired
    assert calls == ["fresh-eyes"] * (2 if changed_brief else 1)


def test_non_object_provider_output_uses_the_configured_stronger_fallback(tmp_path):
    calls = []

    def provider(request, worker, **_kwargs):
        calls.append(worker["model"])
        return [] if worker["model"] == "weak" else answer(request)

    result = WorkflowRunner(app(tmp_path, count=1), provider).start(
        "mapping", fallback(), background=False
    )
    assert result["status"] == "completed", result
    assert calls == ["weak", "strong"]


def test_changed_saved_input_does_not_blame_or_escalate_the_current_product_model(tmp_path):
    application = app(tmp_path, count=1)
    calls = []

    def provider(request, worker, **_kwargs):
        if request["kind"] == "fresh-eyes":
            calls.append((request["packet"].get("level", "subsystem"), worker["model"]))
            if request["packet"].get("level") == "product":
                child = application.store.reviews(str(tmp_path), "fresh-eyes")[0]
                child["result"]["result"].pop("functional_coverage")
                application.store.save_review(
                    str(tmp_path), child["snapshot_id"], child["id"], "fresh-eyes", child["result"]
                )
        return answer(request)

    config = {
        "stages": {
            "fresh-eyes": {
                "provider": "codex",
                "model": "weak",
                "fallbacks": [{"provider": "codex", "model": "strong"}],
            }
        }
    }
    result = WorkflowRunner(application, provider).start("fresh-eyes", config, background=False)
    assert result["status"] == "failed"
    assert calls == [("subsystem", "weak"), ("product", "weak")]
    assert result["attempt_failures"][0]["phase"] == "local"


def test_nested_product_resume_relinks_only_the_repaired_branch(tmp_path, monkeypatch):
    application = app(tmp_path, count=17)
    planner = engine.plan_scopes
    monkeypatch.setattr(
        engine,
        "plan_scopes",
        lambda graph, kind, scope=None, **options: planner(
            graph, kind, scope, **(options | {"batch_size": 1} if kind == "fresh-eyes" else options)
        ),
    )
    repairing = False
    calls = []

    def provider(request, *_args, **_kwargs):
        result = answer(request)
        if request["kind"] == "fresh-eyes":
            calls.append(request["packet"].get("level", "subsystem"))
            if repairing and request["packet"].get("level") != "product":
                result["functional_requirements"] = ["Deliver reliable results for each caller."]
        return result

    runner = WorkflowRunner(application, provider)
    first = runner.start("fresh-eyes", background=False)
    assert first["status"] == "completed", first
    assert len(calls) == 20  # 17 subsystem briefs, two bounded parents, one product.
    path = runner._path(first["run_id"])
    run = json.loads(path.read_text())
    child = next(
        batch
        for batch in run["batches"]
        if batch["kind"] == "fresh-eyes" and "children" not in batch
    )
    row = application.store.get_review(str(tmp_path), child["request_id"], "fresh-eyes")
    row["result"]["result"].pop("functional_coverage")
    application.store.save_review(
        str(tmp_path), row["snapshot_id"], row["id"], "fresh-eyes", row["result"]
    )
    (tmp_path / "anaxigraph/record.json").unlink()
    run["status"] = "failed"
    path.write_text(json.dumps(run))
    repairing = True
    calls.clear()
    repaired = runner.resume(first["run_id"], background=False)
    assert repaired["status"] == "completed", repaired
    assert calls == ["subsystem", "product", "product"]
    saved = json.loads(path.read_text())
    identities = [batch["id"] for batch in saved["batches"]]
    assert len(identities) == len(set(identities))


@pytest.mark.parametrize("rescan", [False, True])
def test_edit_during_model_call_fails_locally_without_paid_fallback(tmp_path, rescan):
    application = app(tmp_path, count=1)
    calls = []

    def provider(request, worker, **_kwargs):
        calls.append(worker["model"])
        (tmp_path / "unit0.py").write_text("def operation_0():\n    return 100\n")
        if rescan:
            application.scan()
        return answer(request)

    result = WorkflowRunner(application, provider).start("mapping", fallback(), background=False)
    assert result["status"] == "failed"
    assert calls == ["weak"]
    assert result["failed_attempts"] == 1
    assert result["attempt_failures"][0]["phase"] == "local"
    assert not any(
        row["payload"].get("status") == "rejected"
        for row in application.evidence.events(100)["items"]
        if row["kind"] == "analysis_result"
    )


def fallback():
    return {
        "stages": {
            "annotate": {
                "provider": "codex",
                "model": "weak",
                "fallbacks": [{"provider": "codex", "model": "strong"}],
            }
        }
    }


@pytest.mark.parametrize(
    "failure",
    [
        ValueError("Storage budget exceeded"),
        OSError("Disk full"),
        sqlite3.OperationalError("database or disk is full"),
    ],
)
def test_local_storage_failure_does_not_retry_model_and_can_resume(tmp_path, monkeypatch, failure):
    application = app(tmp_path, count=1)
    calls = []

    def provider(request, worker, **_kwargs):
        calls.append(worker["model"])
        return answer(request)

    def full(*_args, **_kwargs):
        raise failure

    runner = WorkflowRunner(application, provider)
    with monkeypatch.context() as local:
        local.setattr(application.store, "annotate_batch", full)
        failed = runner.start("mapping", fallback(), background=False)
    assert failed["status"] == "failed"
    assert calls == ["weak"]
    assert failed["attempt_failures"][0]["phase"] == "local"
    result = runner.resume(failed["run_id"], background=False)
    assert result["status"] == "completed", result
    assert calls == ["weak", "weak"]


def test_review_override_is_explicit_and_round_trips_without_changing_selected_passes(tmp_path):
    runner = WorkflowRunner(
        app(tmp_path, count=1), lambda request, *_args, **_kwargs: answer(request)
    )
    dedicated = runner.configuration()
    assert "positive-only" in dedicated["effective_finding_review"]
    chosen = [{"provider": "claude", "model": "intentional-reviewer"}]
    config = runner.configuration({"review_passes": chosen})
    assert "replace" in config["effective_finding_review"]
    assert runner.configuration(copy.deepcopy(config))["review_passes"] == chosen
    run = runner.start("mapping", config, background=False)
    assert run["status"] == "completed", run
    assert run["effective_finding_review"] == config["effective_finding_review"]
    assert (
        "effective_finding_review" in json.loads(runner._path(run["run_id"]).read_text())["config"]
    )
