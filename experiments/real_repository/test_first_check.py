"""Behavior of a proposed first pytest check on a real checkout and a verified recording."""

import json
import os
import subprocess
import sys

import pytest

from anaxigraph.application import Application

from .conftest import git
from .first_check import _combined, _linked, main, rank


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
    assert report["planned"]["first_pytest"] is None
    assert report["planned"]["basis"] == "no_match"
    assert rank(app, "invoice")["names"] == ["test_invoice.py"]
    for target in ["test_invoice.py", "../elsewhere.py", "missing.py"]:
        with pytest.raises(ValueError, match="source paths"):
            rank(app, "invoice", changed=[target])


def test_known_sources_promote_a_direct_test_and_leave_the_other_comparisons_intact(
    tmp_path, monkeypatch
):
    pricing = tmp_path / "pricing.py"
    pricing.write_text("def rate(): return 3\n")
    timestamp = pricing.stat().st_mtime_ns
    (tmp_path / "tax.py").write_text("def amount(): return 4\n")
    (tmp_path / "test_dollars.py").write_text("def test_dollars(): assert True\n")
    direct = "test_checkout.py"
    (tmp_path / direct).write_text(
        "import pricing, tax\ndef test_dollars(): assert pricing.rate() + tax.amount() == 7\n"
    )
    app = Application(tmp_path)
    row = rank(app, "dollars", changed=["tax.py", "pricing.py"])
    assert row["first_pytest"][-1] == "test_dollars.py"
    assert row["observed_owners_for_first"] == []
    plan = row["planned"]
    assert plan["basis"] == "direct_reference"
    assert plan["ranked"] == [direct, "test_dollars.py"]
    assert plan["direct_sources"] == ["pricing.py", "tax.py"]
    command = plan["first_pytest"]
    assert command == ["python", "-m", "pytest", "-q", "--", direct]
    # Even a same-size edit within one second must reach the second interpreter.
    monkeypatch.setenv("PYTHONDONTWRITEBYTECODE", "1")
    subprocess.run([sys.executable, *command[1:]], cwd=tmp_path, check=True)
    pricing.write_text("def rate(): return 5\n")
    os.utime(pricing, ns=(timestamp, timestamp))
    failed = subprocess.run(
        [sys.executable, *command[1:]], cwd=tmp_path, capture_output=True, text=True
    )
    assert failed.returncode == 1 and "test_checkout.py::test_dollars" in failed.stdout


def test_saved_plan_follows_current_calls_without_updating_the_original_map(
    tmp_path, monkeypatch, capsys
):
    root = tmp_path / "app"
    root.mkdir()
    price = root / "price.py"
    price.write_text("def total(): return 3\n")
    (root / "other.py").write_text(price.read_text())
    test = root / "test_invoice.py"
    test.write_text("from price import total\ndef test_invoice(): assert total() == 3\n")
    database = tmp_path / "my#map%20?.sqlite"
    saved = Application(root, database).prepare_change("invoice")
    original = database.read_bytes()
    monkeypatch.setenv("ANAXIGRAPH_EVIDENCE", "off")
    command = ["first_check", str(root), "invoice", "--changed", "price.py"]

    def compare():
        monkeypatch.setattr(sys, "argv", command)
        main()
        fresh = json.loads(capsys.readouterr().out)
        monkeypatch.setattr(sys, "argv", [*command, "--plan-from", str(database)])
        main()
        row = json.loads(capsys.readouterr().out)
        assert row["planned"] == fresh["planned"]
        assert "history" not in row and "owners" not in row
        assert database.read_bytes() == original and not (tmp_path / "my").exists()
        return row

    first = compare()
    assert first["indexing"]["modules_parsed"] == 0
    assert first["snapshot_id"] == saved["snapshot_id"]
    assert first["planned"]["call_example"]["target"] == "symbol:price.py#total"
    timestamp = test.stat().st_mtime_ns
    test.write_text(test.read_text().replace("price", "other"))
    os.utime(test, ns=(timestamp, timestamp))
    edited = compare()
    assert edited["snapshot_id"] != first["snapshot_id"]
    assert edited["indexing"]["modules_parsed"] == 1
    assert edited["planned"]["call_example"] is None
    assert edited["planned"]["basis"] == "names_only"
    test.unlink()
    assert compare()["planned"]["first_pytest"] is None


def test_saved_plan_rejects_missing_maps_wrong_checkouts_and_ignored_options(
    tmp_path, monkeypatch, capsys
):
    root = tmp_path / "app"
    root.mkdir()
    (root / "store.py").write_text("value = 1\n")
    db = tmp_path / "facts.sqlite"
    monkeypatch.setenv("ANAXIGRAPH_EVIDENCE", "off")

    def rejected(message, *extra):
        argv = ["first_check", str(root), "store", "--plan-from", str(db), *extra]
        monkeypatch.setattr(sys, "argv", argv)
        with pytest.raises(SystemExit) as error:
            main()
        assert error.value.code == 2 and message in capsys.readouterr().err

    options = ["--changed", "store.py"]
    rejected("requires --changed")
    for flag in ("--symbol", "--before"):
        rejected("excludes", *options, flag, "unused")
    rejected("readable", *options)
    assert not db.exists()
    other = tmp_path / "other"
    other.mkdir()
    (other / "store.py").write_text("value = 2\n")
    Application(other, db).scan()
    rejected("readable", *options)
    Application(root, db).scan()
    rejected("source paths", "--changed", "deleted.py")


def test_call_example_shows_a_real_case_inside_the_planned_file(tmp_path, monkeypatch):
    price = tmp_path / "price.py"
    price.write_text("def total(): return 3\n")
    (tmp_path / "test_invoice.py").write_text(
        "from price import total\n"
        "def test_invoice_import(): assert total\n"
        "class TestCheckout:\n"
        "    def test_tax(self): assert total() == 3\n"
        "def test_discount(): assert total() == total()\n"
    )
    app = Application(tmp_path)
    plan = rank(app, "invoice", changed=["price.py"])["planned"]
    assert plan["first_pytest"][-1] == "test_invoice.py"
    hint = plan["call_example"]
    assert hint["test_count"] == 2
    assert hint["call_line"] == 4 and hint["target"] == "symbol:price.py#total"
    command = hint["pytest"]
    assert command == [
        "python",
        "-m",
        "pytest",
        "-q",
        "--",
        "test_invoice.py::TestCheckout::test_tax",
    ]
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
    monkeypatch.setenv("PYTHONDONTWRITEBYTECODE", "1")
    subprocess.run([sys.executable, *command[1:]], cwd=tmp_path, check=True)
    price.write_text("def total(): return 4\n")
    assert subprocess.run([sys.executable, *command[1:]], cwd=tmp_path).returncode == 1


def test_call_examples_never_rerank_files_or_promote_fixture_and_helper_calls(tmp_path):
    (tmp_path / "price.py").write_text("def total(): return 3\n")
    (tmp_path / "test_support.py").write_text(
        "import price, pytest\n"
        "@pytest.fixture\ndef test_data(): return price.total()\n"
        "def helper(): return price.total()\n"
        "def test_rebate(): assert helper() == 3\n"
    )
    (tmp_path / "test_summary.py").write_text(
        "from price import total\ndef test_amount(): assert total() == 3\n"
    )
    app = Application(tmp_path)
    plan = rank(app, "rebate", changed=["price.py"])["planned"]
    assert plan["first_pytest"][-1] == "test_support.py"
    assert plan["call_example"] is None
    empty = rank(app, "unrelatedword", changed=["price.py"])["planned"]
    assert empty["first_pytest"] is None and empty["call_example"] is None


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
    fallback = current.pop("planned")
    assert fallback["basis"] == "names_only"
    assert fallback["ranked"] == baseline["names"] and fallback["direct_sources"] == []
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


def test_observed_plan_keeps_name_order_and_runs_from_the_recorded_folder(
    recorded, tmp_path, monkeypatch, capsys
):
    root, evidence = recorded
    record = json.loads(evidence.read_bytes())
    source = "shop/pkg/prices.py"
    order = "shop/tests/test_orders.py"
    price = "shop/tests/test_prices.py"
    record["seconds"][record["tests"].index(order)] = 7.5
    saved = tmp_path / "timed.json"
    saved.write_text(json.dumps(record))
    db = tmp_path / "map.sqlite"
    app = Application(root, db)
    original = rank(app, "prices orders", changed=[source])
    before = db.read_bytes()
    args = ["first_check", str(root), "prices orders", "--changed", source, "--record", str(saved)]
    monkeypatch.setattr(sys, "argv", [*args, "--plan-from", str(db)])
    main()
    result = json.loads(capsys.readouterr().out)
    assert db.read_bytes() == before
    monkeypatch.setattr(sys, "argv", args)
    main()
    assert result["planned"] == json.loads(capsys.readouterr().out)["planned"]
    plan = result["planned"]
    observed = plan.pop("observed")
    assert plan == original["planned"]
    assert observed["run_root"] == "shop" and observed["suite"] == "shop"
    assert observed["run_id"] == record["provenance"]["run_id"]
    matches = observed["matches"]
    assert {row["path"] for row in matches} == {order, price}
    assert [row["path"] for row in matches] == original["names"] == [order, price]
    assert [row["recorded_seconds"] for row in matches] == [7.5, 1]
    for row in matches:
        assert row["sources"] == [source]
        assert row["pytest"] == [
            "python",
            "-m",
            "pytest",
            "-q",
            "--",
            row["path"].removeprefix("shop/"),
        ]
        subprocess.run(
            [sys.executable, *row["pytest"][1:]],
            cwd=root / observed["run_root"],
            check=True,
            capture_output=True,
            env=os.environ | {"PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"},
        )


def test_observed_plan_checks_times_identities_and_checkout_before_suggesting_commands(recorded):
    checkout, path = recorded
    record = json.loads(path.read_bytes())
    app = Application(checkout)
    source = "shop/pkg/prices.py"
    for change in (
        {"revision": "old"},
        {"suite": ""},
        {"provenance": {}},
        {"scope": [None]},
        {"reads": None},
        {"executed": {source: [False, 0]}},
        {"executed": {source: [0, False]}},
        {"executed": {source: "invalid"}},
        {"cases": dict(list(record["cases"].items())[1:])},
        {"cases": dict.fromkeys(record["tests"], ["missing"])},
        {"seconds": []},
        {"seconds": [True] * len(record["tests"])},
        {"seconds": [float("nan")] * len(record["tests"])},
        {"tests": [record["tests"][0]] * len(record["tests"])},
        {"run_root": "../shop"},
        {"run_root": "/"},
        {"run_root": "elsewhere"},
    ):
        with pytest.raises(ValueError):
            rank(app, "prices orders", record | change, changed=[source])
    plan = rank(app, "uniqueunknownname", record, changed=[source])["planned"]
    assert plan["observed"]["matches"] == [] and plan["first_pytest"] is None


def test_wrong_revision_unverified_failure_and_stale_checkout_are_rejected(recorded):
    checkout, path = recorded
    app = Application(checkout)
    record = json.loads(path.read_text())
    for change in (
        {"revision": "stale"},
        {"provenance": {}},
        {"failed": [0]},
        {"files": {}},
        {"cases": {}},
        {"skipped_files": [record["tests"][0]]},
    ):
        with pytest.raises(ValueError, match="verified"):
            rank(app, "orders", record | change)
    for index in (-1, True, len(record["tests"])):
        record["executed"]["shop/pkg/orders.py"] = [index]
        with pytest.raises(ValueError, match="index"):
            rank(app, "shop/pkg/orders.py", record)


def test_named_function_distinguishes_direct_tests_callers_and_filename_clues(tmp_path):
    (tmp_path / "billing.py").write_text("def price(): return 5\ndef label(): pass\n")
    (tmp_path / "test_prices.py").write_text(
        "from billing import price\ndef test_price(): assert price() == 5\n"
    )
    scripts = {
        "invoice": "from billing import price",
        "receipt": "from billing import price",
        "print_order": "from billing import price",
        "title": "from billing import label as price",
    }
    for name, imports in scripts.items():
        (tmp_path / f"{name}.py").write_text(f"{imports}\ndef run(): return price() + price()\n")
    (tmp_path / "test_checkout.py").write_text(
        "from invoice import run\ndef test_total(): assert run() == 10\n"
    )
    (tmp_path / "test_receipt.py").write_text("def test_unknown(): pass\n")
    (tmp_path / "test_title.py").write_text("def test_title(): pass\n")
    symbol = "symbol:billing.py#price"
    app = Application(tmp_path)
    baseline = rank(app, "title")
    row = rank(app, "title", symbols=[symbol])
    result = row.pop("caller_checks")
    assert row == baseline
    assert result["files_pytest"] == [
        "python",
        "-m",
        "pytest",
        "-q",
        "--",
        "test_prices.py",
        "test_checkout.py",
        "test_receipt.py",
    ]
    assert result["total"] == 4
    rows = {c["path"]: c for c in result["callers"]}
    assert rows["invoice.py"]["linked"] == ["test_checkout.py"]
    assert rows["invoice.py"]["line"] == 2
    assert rows["test_prices.py"]["linked"] == ["test_prices.py"]
    assert rows["receipt.py"]["linked"] == []
    assert rows["receipt.py"]["name_hint"] == "test_receipt.py"
    assert rows["print_order.py"]["linked"] == []
    assert "name_hint" not in rows["print_order.py"]
    assert all(c["symbol"] == symbol for c in result["callers"])
    assert "title.py" not in rows
    subprocess.run([sys.executable, *result["files_pytest"][1:]], cwd=tmp_path, check=True)


def test_unresolved_calls_and_imports_without_calls_are_not_caller_evidence(tmp_path):
    (tmp_path / "billing.py").write_text("def total(): return 1\n")
    (tmp_path / "test_bill.py").write_text(
        "from billing import total\ndef test_other(): return unknown.total()\n"
    )
    app = Application(tmp_path)
    result = rank(app, "total", symbols=["symbol:billing.py#total"])["caller_checks"]
    assert result["files_pytest"] is None and result["total"] == 0
    for selected in ["symbol:missing.py#total", "module:billing.py"]:
        with pytest.raises(ValueError, match="function"):
            rank(app, "total", symbols=[selected])


def test_caller_choices_show_bounds_and_do_not_run_untrusted_paths(tmp_path):
    (tmp_path / "shop.py").write_text("def order(): pass\n")
    (tmp_path / "test_empty.py").write_text("from shop import order\norder()\n")
    for n in range(21):
        (tmp_path / f"sale_{n}.py").write_text("from shop import order\norder()\n")
    for n in range(24):
        filename = "test_bad name.py" if n == 0 else f"test_order_{n:02}.py"
        (tmp_path / filename).write_text(
            "from shop import order\ndef test_sale(): order()\nraise RuntimeError('never import')\n"
        )
    row = rank(Application(tmp_path), "order", symbols=["symbol:shop.py#order"])
    result = row["caller_checks"]
    assert result["total"] == 46
    assert len(result["callers"]) == 20
    assert result["eligible_files"] == 23
    assert result["files_pytest"][5:] == [f"test_order_{i:02}.py" for i in (1, 2, 3)]
    assert set(result["files_pytest"][5:]) <= {c["path"] for c in result["callers"]}


def test_public_package_call_leads_to_a_direct_check_of_the_implementation(tmp_path):
    (tmp_path / "project").mkdir()
    (tmp_path / "project" / "__init__.py").write_text("from .api import *\n")
    (tmp_path / "project" / "api.py").write_text("__all__ = ['get']\ndef get(url): pass\n")
    (tmp_path / "test_api.py").write_text(
        "import project\ndef test_get(): project.get('example')\n"
    )
    result = rank(Application(tmp_path), "get", symbols=["symbol:project/api.py#get"])[
        "caller_checks"
    ]
    assert result["files_pytest"][5:] == ["test_api.py"]
    assert result["without_test_link"] == 0
    assert result["callers"][0]["line"] == 2


def test_before_finds_the_first_broken_caller_without_a_symbol_or_test_edit(tmp_path):
    before, after = tmp_path / "before", tmp_path / "after"
    for root in (before, after):
        (root / "store").mkdir(parents=True)
        (root / "store/__init__.py").write_text("from .billing import price\n")
        (root / "test_cart.py").write_text(
            "import store\ndef test_price(): assert store.price(2) == 4\n"
        )
    (before / "store/billing.py").write_text("def price(n): return n * 2\n")
    api = after / "store/billing.py"
    api.write_text("def price(n, rate): return n * rate\n")
    command = [
        sys.executable,
        "-m",
        "experiments.real_repository.first_check",
        str(after),
        "change the rate",
        "--before",
        str(before),
    ]
    result = json.loads(subprocess.check_output(command))
    edits = result["function_edits"]
    assert edits["changed"] == ["symbol:store/billing.py#price"]
    assert edits["baseline"] != edits["candidate"]
    assert result["caller_checks"]["without_caller"] == []
    argv = result["caller_checks"]["files_pytest"]
    assert argv[5:] == ["test_cart.py"]
    for root, expected in [(before, 0), (after, 1), (after, 0)]:
        run = subprocess.run([sys.executable, *argv[1:]], cwd=root, capture_output=True, text=True)
        assert run.returncode == expected, run.stdout + run.stderr
        if expected:
            assert "missing 1 required positional argument" in run.stdout
            api.write_text("def price(n, rate=2): return n * rate\n")


def test_unmapped_and_removed_functions_do_not_borrow_a_caller_from_the_old_map(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    old.mkdir()
    new.mkdir()
    (old / "shop.py").write_text("def cost(): pass\ndef price(): pass\n")
    (old / "test_cost.py").write_text("from shop import cost\ndef test_old(): cost()\n")
    (new / "shop.py").write_text("def price(): return 1\n")
    result = rank(Application(new), "price", before=old)
    assert "symbol:shop.py#cost" in result["function_edits"]["removed"]
    checks = result["caller_checks"]
    assert checks["files_pytest"] is None and checks["without_caller"] == ["symbol:shop.py#price"]


def test_hidden_edits_still_contribute_and_manual_choices_are_additive(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    for root in (old, new):
        root.mkdir()
        (root / "older.py").write_text("def existing(): pass\n")
        (root / "test_older.py").write_text(
            "from older import existing\ndef test_existing(): existing()\n"
        )
        (root / "test_api.py").write_text("from api import z\ndef test_new(): z()\n")
    (new / "api.py").write_text(
        "".join(f"def a{i}(): pass\n" for i in range(21)) + "def z(): pass\n"
    )
    result = rank(Application(new), "add", before=old, symbols=["symbol:older.py#existing"])
    edits, checks = result["function_edits"], result["caller_checks"]
    assert edits["added_count"] == 22 and len(edits["added"]) == 20
    assert checks["without_caller_count"] == 21 and len(checks["without_caller"]) == 20
    assert checks["files_pytest"][5:] == ["test_api.py", "test_older.py"]


def test_before_uses_the_same_exclusions_and_reports_unavailable_sources(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    old.mkdir()
    new.mkdir()
    (old / "ignore.py").write_text("def hidden(): pass")
    (new / "price.py").write_bytes(b"# coding: invalid\n")
    (new / "competing.py").write_text(
        "def rate(): pass\nif enabled:\n    def rate(): pass\ndef stable(): pass\n"
    )
    (new / "__init__.py").touch()
    (old / "old.py").write_text("raise RuntimeError('never run')\n")
    app = Application(new, excluded=("ignore.py",))
    edits = rank(app, "rate", before=old)["function_edits"]
    assert edits["partial_capture"] and edits["removed_count"] == 0
    assert edits["added"] == ["symbol:competing.py#stable"]
    assert set(edits["review"]) == {"price.py", "competing.py", "__init__.py", "old.py"}
    assert "ambiguous" in edits["review"]["competing.py"]
    with pytest.raises(FileNotFoundError):
        rank(app, "rate", before=tmp_path / "missing")


def test_edit_exposes_a_missed_caller_without_dropping_any_type_check(tmp_path):
    old, new = tmp_path / "old", tmp_path / "new"
    for root in (old, new):
        root.mkdir()
        (root / "pyproject.toml").write_text(
            '[tool.mypy]\nfiles = ["api.py", "settings.py"]\ncheck_untyped_defs = true\n'
        )
        (root / "settings.py").write_text("limit: int = 1\n")
        (root / "invoice.py").write_text(
            "from api import cost\n\ndef price() -> int: return cost(1)\n"
        )
    (old / "api.py").write_text("def cost(n: int) -> int: return n * 2\n")
    (new / "api.py").write_text("def cost(n: int, rate: int) -> int: return n * rate\n")
    args = [
        sys.executable,
        "-m",
        "experiments.real_repository.first_check",
        str(new),
        "change the rate",
        "--before",
        str(old),
    ]
    checks = json.loads(subprocess.check_output(args))["caller_checks"]
    assert checks["files_pytest"] is None
    advice = checks["mypy"]
    assert advice["additional"] == ["invoice.py"]
    assert advice["argv"] == [
        "mypy",
        "--config-file",
        "pyproject.toml",
        "api.py",
        "settings.py",
        "invoice.py",
    ]

    def run(*command):
        return subprocess.run(
            [sys.executable, "-m", *command], text=True, capture_output=True, cwd=new
        )

    assert run("mypy").returncode == 0
    (new / "settings.py").write_text("limit: int = 'bad'\n")
    failed = run(*advice["argv"])
    assert failed.returncode == 1
    assert "settings.py:1: error:" in failed.stdout
    assert "invoice.py:3: error:" in failed.stdout and "rate" in failed.stdout
    (new / "settings.py").write_text("limit: int = 1\n")
    (new / "api.py").write_text("def cost(n: int, rate: int = 2) -> int: return n * rate\n")
    assert run(*advice["argv"]).returncode == 0


def test_type_check_uses_all_callers_and_keeps_a_call_site_for_each_suggestion(tmp_path):
    (tmp_path / "pyproject.toml").write_text('[tool.mypy]\nfiles = ["core"]\n')
    (tmp_path / "core").mkdir()
    (tmp_path / "core/__init__.py").write_text("def cost(): pass\n")
    for i in range(23):
        (tmp_path / f"core/internal{i}.py").write_text("import core\ncore.cost()\n")
    (tmp_path / "shop.py").write_text("import core\ncore.cost()\n")
    report = rank(Application(tmp_path), "cost", symbols=["symbol:core/__init__.py#cost"])
    row = report["caller_checks"]
    assert row["total"] == 24 and len(row["callers"]) == 20
    assert row["mypy"]["additional"] == ["shop.py"]
    assert any(c["path"] == "shop.py" and c["line"] == 2 for c in row["callers"])
