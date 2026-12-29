"""Behavior of a proposed first pytest check on a real checkout and a verified recording."""

import json
import subprocess
import sys

import pytest

from anaxigraph.application import Application

from .first_check import _combined, rank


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
