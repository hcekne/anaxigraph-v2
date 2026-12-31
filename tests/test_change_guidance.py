"""Task briefs turn saved evidence into restrained, actionable coding advice."""

from __future__ import annotations

import copy
import json
from dataclasses import replace

import pytest

from anaxigraph.analysis.charter import CHARTER
from anaxigraph.analysis.guidance import prepare
from anaxigraph.application import Application
from anaxigraph.contracts import Edge, Graph, Node, Snapshot


def test_plan_uses_all_100_paths_and_flags_early_checks_for_new_directories(tmp_path):
    (tmp_path / "stock.py").write_text("def count(): pass\n")
    (tmp_path / "test_stock.py").write_text("import stock\ndef test_count(): stock.count()\n")
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    (scripts / "verify.sh").write_text(
        "touch unexpected\npython scripts/inventory.py --check\n./scripts/missing.sh\n"
    )
    (scripts / "inventory.py").write_text("raise RuntimeError('never run this')\n")
    (scripts / "verify-full.sh").write_text("./scripts/verify.sh\n")
    files = [f"app/new/part_{i}.py" for i in range(99)] + ["stock.py"]
    app = Application(tmp_path)
    plan = app.assess_plan("Implement stock counter", files)
    assert plan["files"] == files
    assert plan["test_examples"]["matches"][0]["path"] == "test_stock.py"
    advice = plan["verification"]
    assert advice["new_directories"] == ["app/new"]
    assert advice["entry_points"] == ["scripts/verify.sh", "scripts/verify-full.sh"]
    assert advice["referenced_scripts"] == ["scripts/inventory.py"]
    assert "collection" in advice["advice"]
    assert not (tmp_path / "unexpected").exists()
    assert not app.validate_change()["completion_allowed"]
    with pytest.raises(ValueError, match="100"):
        app.assess_plan("Implement counter", files + ["extra.py"])
    with pytest.raises(ValueError, match="relative"):
        app.assess_plan("Implement counter", [*files[:-1], "../outside.py"])


def test_script_hints_bound_output_and_report_unreadable_entries(tmp_path):
    (tmp_path / "verify.sh").write_text("#" * 17000)
    (tmp_path / "check.sh").write_text("\n".join(f"./step{i}.sh" for i in range(9)))
    for i in range(9):
        (tmp_path / f"step{i}.sh").write_text("exit 1\n")
    plan = Application(tmp_path).assess_plan("add checks", [f"part{i}/new.py" for i in range(10)])
    advice = plan["verification"]
    assert advice["unreadable"] == ["verify.sh"]
    assert advice["truncated"]
    assert len(advice["referenced_scripts"]) == len(advice["new_directories"]) == 8


@pytest.mark.parametrize(
    "name,body",
    [
        ("test_bill.py", "def test_missing_link(): pass"),
        ("test_other.py", "import bill\ndef test_different_name(): pass"),
        ("test_bill.py", "import bill\ndef helper(): pass"),
        ("test_bill.py", "import bill\ndef helper():\n    def test_nested(): pass"),
        ("test_bill.py", "import bill\n@pytest.fixture()\ndef test_input(): pass"),
        ("bad path/test_bill.py", "import bill\ndef test_path(): pass"),
        ("-k/test_bill.py", "import bill\ndef test_option(): pass"),
    ],
)
def test_plan_needs_a_matching_name_direct_reference_and_test_example(tmp_path, name, body):
    (tmp_path / "bill.py").write_text("def price(): return 4\n")
    test = tmp_path / name
    test.parent.mkdir(exist_ok=True)
    test.write_text(body + "\n")
    plan = Application(tmp_path).assess_plan("check totals", ["bill.py", name])
    assert plan["test_examples"] is None


def test_plan_examples_respect_file_order_and_do_not_execute_project_code(tmp_path):
    sources = []
    for name in ("tax", "items", "receipt", "discount"):
        sources.append(f"{name}.py")
        (tmp_path / sources[-1]).write_text("raise RuntimeError('no import')\n")
        (tmp_path / f"test_{name}.py").write_text(
            f"import {name}\nclass TestBill:\n    def test_payment(self): pass\n"
        )
    app = Application(tmp_path)
    plan = app.assess_plan("check totals", ["new.py", *sources, "tax.py"])
    hints = plan["test_examples"]
    assert hints["total"] == 4
    assert [item["source"] for item in hints["matches"]] == sources[:3]
    assert hints["matches"][0] == {
        "source": "tax.py",
        "path": "test_tax.py",
        "line": 3,
        "argv": ["python", "-m", "pytest", "-q", "--", "test_tax.py"],
    }
    assert "consumer" in hints["advice"]
    assert not app.validate_change()["completion_allowed"]


def test_exact_examples_stay_first_when_other_modules_have_package_or_private_names(tmp_path):
    files = {
        "analysis/__init__.py": "",
        "analysis/delivery.py": "raise RuntimeError('do not import')",
        "_payments.py": "raise RuntimeError('do not import')",
        "billing.py": "raise RuntimeError('do not import')",
        "test_payments.py": "import _payments",
        "test_delivery_analysis.py": "import analysis.delivery",
        "test_analysis_delivery.py": "import analysis.delivery",
        "test_billing.py": "import billing",
    }
    for name, body in files.items():
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(body + ("\ndef test_case(): pass\n" if name.startswith("test_") else "\n"))
    app = Application(tmp_path)
    files_to_change = ["_payments.py", "analysis/delivery.py", "billing.py"]
    plan = app.assess_plan("change the billing contract", files_to_change)
    hints = plan["test_examples"]
    assert hints["total"] == 4
    assert [(item["source"], item["path"]) for item in hints["matches"]] == [
        ("billing.py", "test_billing.py"),
        ("_payments.py", "test_payments.py"),
        ("analysis/delivery.py", "test_analysis_delivery.py"),
    ]
    assert not app.validate_change()["completion_allowed"]


def test_a_test_with_multiple_links_keeps_the_exact_owner(tmp_path):
    (tmp_path / "inventory").mkdir()
    (tmp_path / "inventory/price.py").write_text("COST = 1\n")
    (tmp_path / "inventory_price.py").write_text("VALUE = 2\n")
    (tmp_path / "test_inventory_price.py").write_text(
        "import inventory.price\nimport inventory_price\ndef test_total(): pass\n"
    )
    app = Application(tmp_path)
    plan = app.assess_plan("compare prices", ["inventory/price.py", "inventory_price.py"])
    assert plan["test_examples"]["total"] == 1
    assert plan["test_examples"]["matches"][0]["source"] == "inventory_price.py"


@pytest.mark.parametrize(
    "source,test,body",
    [
        ("_bill.py", "test_bill.py", "def test_other(): pass"),
        ("__bill.py", "test_bill.py", "import __bill\ndef test_double(): pass"),
        ("_bill.py", "test_bill.py", "import _bill\n@pytest.fixture\ndef test_example(): pass"),
        ("api/bill.py", "test_new_bill.py", "import api.bill\ndef test_other(): pass"),
        ("api/bill.py", "bad path/test_api_bill.py", "import api.bill\ndef test_other(): pass"),
    ],
)
def test_additional_examples_keep_link_name_and_collection_requirements(
    tmp_path, source, test, body
):
    for name, text in [(source, "VALUE = 3"), (test, body)]:
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(text + "\n")
    assert Application(tmp_path).assess_plan("check billing", [source])["test_examples"] is None


def graph_and_matches():
    billing = Node(
        "module:billing.py",
        "module",
        "billing",
        "billing.py",
        data={
            "annotation_status": "current",
            "annotation": {
                "overview": "Retrieve invoices for an authorized tenant.",
                "contracts": [
                    {
                        "statement": "Preserve tenant isolation.",
                        "basis": "declared",
                        "evidence": [{"path": "billing.py", "line": 1}],
                    }
                ],
            },
        },
    )
    function = Node(
        "function:billing.py:list_invoices", "function", "list_invoices", "billing.py", 20
    )
    caller = Node("module:api/export.py", "module", "export", "api/export.py")
    tests = Node(
        "module:tests/test_billing.py",
        "module",
        "test_billing",
        "tests/test_billing.py",
        data={"is_test": True},
    )
    docs = Node("module:docs/start.md", "module", "start", "docs/start.md")
    snapshot = Snapshot(
        "snapshot-1",
        "/fixture",
        "revision-1",
        False,
        {n.path: "a" * 64 for n in (billing, caller, tests, docs)},
        "now",
    )
    graph = Graph(
        snapshot,
        (billing, function, caller, tests, docs),
        (
            Edge(caller.id, function.id, "calls", caller.path),
            Edge(tests.id, function.id, "calls", tests.path),
        ),
    )
    matches = [
        {
            "id": function.id,
            "name": function.name,
            "path": function.path,
            "overview": "Retrieve existing invoices.",
        }
    ]
    return graph, matches


def pattern_review(graph, **evaluation):
    item = {
        "module_id": "module:billing.py",
        "pattern_id": "adapter",
        "opportunity": 2,
        "current_fit": "partial",
        "proposed_change": "Contain export-specific serialization behind the existing billing interface.",
        "pros": ["Preserves the existing billing owner."],
        "cons": ["Adds an interface that may not be needed for one format."],
        "alternative": "Keep one local formatter until another format is needed.",
        "evidence": [{"path": "billing.py", "line": 20}],
    }
    item.update(evaluation)
    return {
        "id": "pattern-review",
        "kind": "patterns",
        "status": "current",
        "snapshot_id": graph.snapshot.id,
        "result": {"scope": ["module:billing.py"], "result": {"evaluations": [item]}},
    }


def test_existing_behavior_contract_consumers_and_tests_guide_the_change():
    graph, matches = graph_and_matches()
    brief = prepare(graph, matches, "Add CSV export of invoices")
    steps = brief["implementation_advice"]["steps"]
    reuse = next(step for step in steps if step["kind"] == "placement-and-reuse")
    assert reuse["owner"] == "module:billing.py"
    assert "list_invoices" in reuse["suggestion"]
    assert reuse["evidence"] == [{"path": "billing.py", "line": 20}]
    contract = brief["contracts"][0]
    assert "tenant isolation" in contract["statement"]
    checks = next(step for step in steps if step["kind"] == "compatibility-and-tests")
    assert checks["consumers"] == ["api/export.py"]
    assert checks["tests"] == ["tests/test_billing.py"]
    assert "no tests were executed" in " ".join(brief["uncertainty"])


def test_documentation_is_not_an_implementation_starting_point():
    graph, _ = graph_and_matches()
    brief = prepare(graph, [{"id": "module:docs/start.md", "path": "docs/start.md"}], "Add export")
    assert brief["likely_owners"] == []
    advice = brief["implementation_advice"]
    assert advice["steps"][0]["basis"] == "insufficient-evidence"
    assert advice["review_proposals"] == []
    assert not any(step.get("owner") == "module:docs/start.md" for step in advice["steps"])


def test_current_positive_review_is_a_proposal_with_costs_and_a_simpler_option():
    graph, matches = graph_and_matches()
    brief = prepare(graph, matches, "Add export", [pattern_review(graph)])
    proposal = brief["implementation_advice"]["review_proposals"][0]
    assert proposal["status"] == "proposal-needs-source-verification"
    assert proposal["pros"] and proposal["cons"] and proposal["simpler_alternative"]
    assert proposal["expand"] == "review:pattern-review"
    assert proposal["evidence"] == [{"path": "billing.py", "line": 20}]


def test_stale_unrelated_unknown_zero_and_ungrounded_patterns_do_not_become_advice():
    graph, matches = graph_and_matches()
    stale = pattern_review(graph) | {"status": "stale"}
    old_snapshot = pattern_review(graph) | {"snapshot_id": "old"}
    wrong_scope = pattern_review(graph, module_id="module:api/export.py")
    reviews = [
        stale,
        old_snapshot,
        wrong_scope,
        pattern_review(graph, opportunity=None),
        pattern_review(graph, opportunity=0),
        pattern_review(graph, evidence=[]),
    ]
    assert (
        prepare(graph, matches, "Add export", reviews)["implementation_advice"]["review_proposals"]
        == []
    )


def test_fresh_eyes_retains_three_options_for_design_work_without_a_winner():
    graph, matches = graph_and_matches()
    review = {
        "id": "blind-review",
        "kind": "fresh-eyes",
        "status": "current",
        "snapshot_id": graph.snapshot.id,
        "result": {
            "scope": ["module:billing.py"],
            "result": {
                "alternatives": [
                    {
                        "name": name,
                        "design": f"Deliver behavior using {name}.",
                        "pros": ["Clear ownership."],
                        "cons": ["Operational tradeoff."],
                    }
                    for name in ("Local process", "Queued processing", "Declarative rules")
                ]
            },
        },
    }
    proposal = prepare(graph, matches, "Refactor invoice architecture", [review])[
        "implementation_advice"
    ]["review_proposals"][0]
    assert len(proposal["alternatives"]) == 3
    assert "winner" not in proposal
    assert proposal["status"] == "three-unverified-design-options"
    mixed = prepare(
        graph, matches, "Assess architectural options", [pattern_review(graph), review]
    )["implementation_advice"]["review_proposals"]
    assert {item["kind"] for item in mixed} == {"pattern", "fresh-eyes"}
    assert len(next(item for item in mixed if item["kind"] == "fresh-eyes")["alternatives"]) == 3
    assert (
        prepare(graph, matches, "Fix invoice rounding", [review])["implementation_advice"][
            "review_proposals"
        ]
        == []
    )


def test_stale_contracts_require_verification_and_input_is_unchanged():
    graph, matches = graph_and_matches()
    data = copy.deepcopy(graph.nodes[0].data)
    data["annotation_status"] = "stale"
    changed = replace(graph, nodes=(replace(graph.nodes[0], data=data), *graph.nodes[1:]))
    before = copy.deepcopy(changed)
    brief = prepare(changed, matches, "Add export")
    contract = brief["contracts"][0]
    assert contract["annotation_status"] == "stale"
    assert "verify stale" in brief["implementation_advice"]["steps"][0]["suggestion"]
    assert changed == before


def test_large_saved_descriptions_produce_a_bounded_progressive_brief():
    graph, matches = graph_and_matches()
    data = copy.deepcopy(graph.nodes[0].data)
    data["annotation"]["overview"] = "overview " * 1000
    data["annotation"]["contracts"] *= 30
    graph = replace(graph, nodes=(replace(graph.nodes[0], data=data), *graph.nodes[1:]))
    matches *= 20
    review = pattern_review(
        graph, pros=["possible benefit " * 100] * 10, cons=["possible cost " * 100] * 10
    )
    brief = prepare(graph, matches, "Assess architecture " * 200, [review])
    assert len(json.dumps(brief, ensure_ascii=False).encode()) <= 7000
    assert len(json.dumps(brief, ensure_ascii=False, indent=2).encode()) <= 7000
    assert brief["contract_overflow"] > 0
    assert brief["task_truncated"]
    principles = {item["id"]: item["guidance"] for item in CHARTER}
    steps = {item["kind"]: item for item in brief["implementation_advice"]["steps"]}
    placement = steps["placement-and-reuse"]["suggestion"]
    checks = steps["compatibility-and-tests"]["suggestion"]
    assert principles["ownership"] in placement
    assert principles["change-locality"] in placement
    assert principles["component-tests"] in checks
    assert principles["effects"] in checks
    assert "independent deployment" in checks and "required project checks" in checks
    assert "auth/schema/runtime/build" in checks and "runtime registrations" in checks
    assert "principles" not in brief["implementation_advice"]


def test_executable_owners_are_preferred_to_test_matches():
    graph, matches = graph_and_matches()
    tests = {"id": "module:tests/test_billing.py", "path": "tests/test_billing.py"}
    brief = prepare(graph, [tests, *matches], "Add invoice export")
    assert brief["likely_owners"][0]["path"] == "billing.py"
    assert brief["implementation_advice"]["steps"][0]["owner"] == "module:billing.py"
