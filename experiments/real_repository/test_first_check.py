"""Behavior of a proposed first pytest check on a real checkout and a verified recording."""

import json
import subprocess
import sys

import pytest

from anaxigraph.application import Application

from .conftest import git
from .first_check import _combined, _linked, rank


def test_search_uses_names_not_bodies_and_has_no_command_for_no_match(tmp_path):
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_invoice.py").write_text("def test_receipt():\n    assert 'balance'\n")
    (tests / "test_balance.py").write_text("def test_due():\n    assert True\n")
    app = Application(tmp_path)
    suggestion = rank(app, "show the outstanding balance")
    assert suggestion["names"] == suggestion["combined"] == ["tests/test_balance.py"]
    assert suggestion["observed_owners_for_first"] == []
    subprocess.run([sys.executable, *suggestion["first_pytest"][1:]], cwd=tmp_path, check=True)
    absent = rank(app, "convert currencies")
    assert absent["combined"] == [] and absent["first_pytest"] is None


def test_only_the_first_observed_name_moves_ahead_of_unrelated_names():
    names = ["other", "billing", "payment", "checkout", "invoice"]
    assert _combined(names, {"unrelated": ["orders.py"]}) == names[:3]
    observed = {"invoice": ["invoice.py"], "checkout": ["orders.py"]}
    assert _combined(names, observed) == ["checkout", "other", "billing"]
    assert _combined([], observed) == []


def test_direct_references_are_a_separate_guess_from_execution(tmp_path):
    (tmp_path / "billing.py").write_text("def amount(): return 1\n")
    order = tmp_path / "order.py"
    order.write_text("import billing\ndef amount(): return billing.amount()\n")
    for name, module in (("quartz", "missing"), ("second", "order"), ("third", "billing")):
        (tmp_path / f"test_{name}.py").write_text(
            f"from {module} import amount\ndef test_quartz(): assert amount() == 1\n"
        )
    app = Application(tmp_path)
    row = rank(app, "billing.py quartz")
    assert row["owners"][0] == "billing.py"
    assert row["names"][0] == "test_quartz.py"
    assert row["linked_first"] == ["test_third.py", *row["names"][:2]]
    assert row["combined"] == row["names"]
    assert row["observed_owners_for_first"] == []
    assert row["first_pytest"][-1] == "test_quartz.py"
    links = _linked(app._current(), ["billing.py", "order.py"], row["names"])
    assert links["linked_any"][0] == "test_second.py"
    assert links["linked_first"] == row["linked_first"]
    assert _linked(app._current(), [], row["names"])["linked_first"] == row["names"]
    assert rank(app, "unrelateduniqueterm")["linked_any"] == []
    order.write_text("from billing import amount\n")
    assert rank(app, "billing.py quartz")["linked_first"][0] == "test_second.py"


def test_test_like_production_modules_and_nested_helpers_are_not_pytest_commands(tmp_path):
    (tmp_path / "test_selection.py").write_text("def select_tests(): pass\n")
    (tmp_path / "test_record.py").write_text("def record():\n    def test_of(context): pass\n")
    (tmp_path / "test_invoice.py").write_text(
        "class TestInvoice:\n    def test_total(self): assert True\n"
    )
    app = Application(tmp_path)
    report = rank(app, "selection record", changed=["test_selection.py", "test_record.py"])
    assert report["first_pytest"] is None
    assert report["history"]["status"] == "unavailable"
    assert report["history"]["reranked"] == []
    assert rank(app, "invoice")["names"] == ["test_invoice.py"]
    for target in ["test_invoice.py", "../elsewhere.py", "missing.py"]:
        with pytest.raises(ValueError, match="source paths"):
            rank(app, "invoice", changed=[target])


def test_history_is_bounded_by_the_checkout_and_only_reorders_name_matches(tmp_path):
    root = tmp_path / "app"
    root.mkdir()
    git(root, "init", "-q")
    (root / "price.py").write_text("rate = 1\n")
    first, second = "test_amount.py", "test_invoice.py"
    (root / first).write_text("def test_amount(): pass\n")
    (root / second).write_text("def test_amount(): pass\n")
    git(root, "add", ".")
    git(root, "commit", "-qm", "Start")
    (root / "price.py").write_text("rate = 2\n")
    (root / second).write_text("def test_amount(): assert True\n")
    git(root, "commit", "-qam", "Edit invoice and price")
    app = Application(root, tmp_path / "state.sqlite")
    query = "amount"
    baseline = rank(app, query)
    current = rank(app, query, changed=["price.py"])
    history = current.pop("history")
    assert current == baseline
    assert history["through_revision"] == current["revision"]
    assert current["names"] == [first, second]
    assert history["reranked"] == [{"path": second, "commits": 2}, {"path": first, "commits": 1}]
    assert history["suggestions"][0]["with_paths"] == ["price.py"]
    git(root, "checkout", "-q", "--detach", "HEAD^")
    before = rank(app, query, changed=["price.py"])
    assert before["revision"] != current["revision"]
    assert before["history"]["through_revision"] == before["revision"]
    assert before["history"]["reranked"] == [
        {"path": first, "commits": 1},
        {"path": second, "commits": 1},
    ]


def test_suggestion_reports_the_observed_owner_from_a_verified_record(recorded):
    checkout, path = recorded
    app = Application(checkout)
    record = json.loads(path.read_text())
    report = rank(app, "shop/pkg/prices.py and orders", record)
    assert "shop/pkg/prices.py" in report["owners"]
    assert set(report["combined"]) <= set(record["tests"])
    assert "shop/pkg/prices.py" in report["observed_owners_for_first"]
    assert len(set(report["combined"])) == len(report["combined"])
    assert rank(app, "unknown_currency", record)["first_pytest"] is None


def test_wrong_revision_unverified_failure_and_stale_checkout_are_rejected(recorded):
    checkout, path = recorded
    app = Application(checkout)
    record = json.loads(path.read_text())
    for change in ({"revision": "stale"}, {"provenance": {}}, {"failed": [0]}, {"files": {}}):
        with pytest.raises(ValueError, match="verified"):
            rank(app, "orders", record | change)
    for index in (-1, True, len(record["tests"])):
        record["executed"]["shop/pkg/orders.py"] = [index]
        with pytest.raises(ValueError, match="index"):
            rank(app, "shop/pkg/orders.py", record)
