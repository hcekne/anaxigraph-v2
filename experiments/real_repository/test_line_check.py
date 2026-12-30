"""Checks suggested from the caller's own pytest contexts and matching JUnit report."""

import json
import subprocess
import sys

import pytest

from .line_check import Recording, _first, _functions, _timings


def reports(recorded):
    root, output = recorded
    paths = [output.parent / name for name in ("shop.coverage", "reads.json", "junit.xml")]
    return root, *paths


def test_suggested_commands_run_from_the_original_directory_and_leave_evidence_alone(recorded):
    root, *files = reports(recorded)
    original = [p.read_bytes() for p in files]
    run = Recording(root, *files, run_root="shop")
    advice = run.suggest("total prices", "shop/pkg/prices.py", 5)
    assert advice["run_root"] == "shop"
    exact = advice["exact"]
    assert exact["functions"] == 2
    assert exact["first_pytest"][-1] == "tests/test_prices.py::test_total"
    assert exact["wider_pytest"][-1] == "tests/test_prices.py"
    for key in ("first_pytest", "wider_pytest"):
        subprocess.run(
            [sys.executable, *exact[key][1:]],
            cwd=root / advice["run_root"],
            check=True,
            capture_output=True,
            timeout=30,
        )
    declaration = run.suggest("total prices", "shop/pkg/prices.py", 4)
    assert declaration["exact"] is None and declaration["file"]
    assert [p.read_bytes() for p in files] == original
    for path, line in [("unknown.py", 1), ("shop/pkg/prices.py", 0), ("shop/pkg/prices.py", True)]:
        with pytest.raises(ValueError, match="positive"):
            run.suggest("prices", path, line)


def test_coverage_replaced_between_suggestions_cannot_supply_a_result(recorded, tmp_path):
    root, coverage, reads, junit = reports(recorded)
    copy = tmp_path / "coverage"
    copy.write_bytes(coverage.read_bytes())
    run = Recording(root, copy, reads, junit, "shop")
    assert run.suggest("total", "shop/pkg/prices.py", 5)["exact"]
    copy.write_bytes(b"next run")
    with pytest.raises(ValueError, match="Coverage changed"):
        run.suggest("total", "shop/pkg/prices.py", 5)


@pytest.mark.parametrize("artifact", ["coverage", "junit", "revision"])
def test_unrelated_inputs_cannot_supply_an_observation(recorded, tmp_path, artifact):
    root, coverage, reads, junit = reports(recorded)
    replacement = tmp_path / "unrelated"
    if artifact == "revision":
        data = json.loads(reads.read_text())
        data["recording"]["revision"] = "stale"
        replacement.write_text(json.dumps(data))
        reads = replacement
    else:
        replacement.write_bytes(b"unrelated")
        if artifact == "coverage":
            coverage = replacement
        else:
            junit = replacement
    with pytest.raises(ValueError, match="recording"):
        Recording(root, coverage, reads, junit, "shop")


def test_missing_worker_and_wrong_working_directory_are_rejected(recorded, tmp_path):
    root, coverage, reads, junit = reports(recorded)
    data = json.loads(reads.read_text())
    data["workers"] = ["gw0"]
    replacement = tmp_path / "reads.json"
    replacement.write_text(json.dumps(data | {"workers": [], "filtered": True}))
    with pytest.raises(ValueError, match="filtered"):
        Recording(root, coverage, replacement, junit, "shop")
    replacement.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="reads report"):
        Recording(root, coverage, replacement, junit, "shop")
    with pytest.raises(ValueError, match="working directory"):
        Recording(root, coverage, reads, junit, "../shop")
    with pytest.raises(ValueError, match="cannot be matched"):
        Recording(root, coverage, reads, junit)


def test_only_matching_test_calls_supply_a_command_and_its_time_includes_all_parameters(tmp_path):
    junit = tmp_path / "suite.xml"
    junit.write_text(
        '<testsuite><testcase classname="tests.test_bill.TestTotals" name="test_amount[one::two]" time="1.5"/>'
        '<testcase classname="tests.test_bill.TestTotals" name="test_amount[three]" time="2.0"/></testsuite>'
    )
    base = "tests/test_bill.py::TestTotals::test_amount"
    call = base + "[one::two]|run"
    commands, seconds = _functions(
        [
            call,
            base + "[three]|setup",
            base + "[three]|teardown",
            base + "[other]|run",
            "missing.py::test_amount|run",
            "",
        ],
        {"tests/test_bill.py"},
        junit,
    )
    assert commands == {call: base} and seconds == {base: 3.5}
    candidates = {base, "tests/test_offer.py::test_disc"}
    seconds["tests/test_offer.py::test_disc"] = 0.5
    assert _first(candidates, seconds, "amount")["first_pytest"][-1] == base
    assert _first(candidates, seconds, "shipping")["recorded_seconds"] == 0.5
    assert _first(set(), seconds, "shipping") is None


@pytest.mark.parametrize("bad", ["<skipped/>", "<failure/>", "<error/>", "duplicate", "nan"])
def test_unsuitable_or_ambiguous_test_reports_are_rejected(tmp_path, bad):
    case = '<testcase classname="test_a" name="test_one" time="1">{}</testcase>'
    content = case.format("") * 2 if bad == "duplicate" else case.format(bad)
    if bad == "nan":
        content = content.replace('time="1"', 'time="nan"')
    report = tmp_path / "results.xml"
    report.write_text(f"<testsuite>{content}</testsuite>")
    with pytest.raises(ValueError):
        _timings(report)
