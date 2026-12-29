"""Source-supported test roles preserve lookup, graph links and explicit review scopes."""

import json
import os
import shutil
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest
from test_workflows import answer

import anaxigraph.indexing as indexing
from anaxigraph import recorder
from anaxigraph.analysis import plan_scopes
from anaxigraph.analysis.charter import module_facts
from anaxigraph.analysis.health import map_health
from anaxigraph.application import Application
from anaxigraph.indexing import discovery
from anaxigraph.indexing.test_record import junit_cases
from anaxigraph.workflows.engine import WorkflowRunner


def write(root, path, source):
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(source)


def modules(app):
    return {node.path: node for node in app._current().nodes if node.kind == "module"}


def project(root, import_line="from conftest import account"):
    write(root, "billing.py", "def charge(value):\n    return value\n")
    write(root, "checks/conftest.py", "def account():\n    return 1\n")
    write(
        root,
        "checks/case.py",
        import_line + "\nfrom billing import charge\n\n"
        "def helper():\n    return charge(1)\n\n"
        "def test_charge_once():\n    assert helper() == 1\n",
    )
    app = Application(root)
    app.scan()
    return app


@pytest.mark.parametrize(
    "import_line",
    [
        "from conftest import account",
        "from .conftest import account",
        "from fixtures.conftest import account as example",
        "import conftest as fixtures",
    ],
)
def test_unconventional_filename_needs_both_fixture_import_and_test_definition(
    tmp_path, import_line
):
    app = project(tmp_path, import_line)
    observed = modules(app)
    test = observed["checks/case.py"]
    assert test.data["is_test"] is True
    assert test.data["test_basis"] == "conftest-import-and-test-definition"
    assert observed["billing.py"].data["is_test"] is False
    assert map_health(app._current())["test_modules"] == {"total": 1, "linked_to_code": 1}
    assert all(
        node.data["is_test"] is True
        for node in app._current().nodes
        if node.path == test.path and node.kind == "function"
    )


@pytest.mark.parametrize(
    "source",
    [
        "def test_connection():\n    return True\n",
        "from conftest import account\ndef connect():\n    return account()\n",
        "from contest import account\ndef test_charge():\n    assert account()\n",
        'description = "from conftest import account; def test_charge(): pass"\n',
        "from conftest import account\ndef factory():\n    def test_inner():\n        pass\n",
        "from conftest import account\nclass test_contract:\n    pass\n",
    ],
)
def test_one_suggestive_word_or_nested_factory_does_not_establish_a_test_role(tmp_path, source):
    write(tmp_path, "component.py", source)
    app = Application(tmp_path)
    app.scan()
    assert modules(app)["component.py"].data["is_test"] is False


def test_new_roles_create_test_links_that_survive_saved_parts_and_dependency_relinking(tmp_path):
    app = project(tmp_path)
    graph = app._current()
    billing = modules(app)["billing.py"]
    facts = module_facts(graph, billing)
    assert facts["observed_test_paths"] == ["checks/case.py"]
    test_links = [
        edge for edge in graph.edges if edge.path == "checks/case.py" and edge.kind == "tests"
    ]
    assert any(edge.target == "symbol:billing.py#charge" for edge in test_links)
    assert any(edge.target == "symbol:checks/case.py#helper" for edge in test_links)
    reopened = Application(tmp_path)
    write(tmp_path, "billing.py", "def charge(value, currency='GBP'):\n    return value\n")
    reopened.scan()
    after = reopened._current()
    links = [edge for edge in after.edges if edge.path == "checks/case.py" and edge.kind == "tests"]
    assert set(links) == set(test_links)
    assert len(links) == len(set(links))
    assert reopened.indexer.last_scan["modules_parsed"] == 1
    assert (
        modules(reopened)["checks/case.py"].data["test_basis"]
        == "conftest-import-and-test-definition"
    )
    assert module_facts(after, modules(reopened)["billing.py"])["observed_test_paths"] == [
        "checks/case.py"
    ]


def test_removing_source_evidence_clears_the_role_and_derived_test_links(tmp_path):
    app = project(tmp_path)
    source = tmp_path / "checks/case.py"
    source.write_text(source.read_text().replace("from conftest import account", "value = 1"))
    app.scan()
    node = modules(app)["checks/case.py"]
    assert node.data["is_test"] is False and "test_basis" not in node.data
    assert not any(edge.kind == "tests" and edge.path == node.path for edge in app._current().edges)
    assert any(
        edge.kind == "calls" and edge.target == "symbol:billing.py#charge"
        for edge in app._current().edges
        if edge.path == node.path
    )


def test_default_mapping_and_patterns_skip_source_supported_tests_but_explicit_scope_runs(tmp_path):
    app = project(tmp_path)
    assert plan_scopes(app._current(), "patterns") == [["module:billing.py"]]
    calls = []

    def provider(request, *_args, **_kwargs):
        calls.extend(node["path"] for node in request["packet"]["modules"])
        return answer(request)

    runner = WorkflowRunner(app, provider)
    assert runner.start("mapping", background=False)["status"] == "completed"
    assert calls == ["billing.py"]
    assert (
        runner.start("mapping", scope=["checks/case.py"], background=False)["status"] == "completed"
    )
    assert calls == ["billing.py", "checks/case.py"]


@pytest.mark.parametrize("task", ["Fix test_charge_once", "Fix checks/case.py"])
def test_explicit_test_function_and_path_still_own_a_test_change(tmp_path, task):
    app = project(tmp_path)
    brief = app.prepare_change(task)
    assert brief["likely_owners"][0]["path"] == "checks/case.py"
    if "test_charge_once" in task:
        assert brief["likely_owners"][0]["evidence"] == [{"path": "checks/case.py", "line": 7}]
    ordinary = app.prepare_change("Improve charge calculations")
    assert ordinary["likely_owners"][0]["path"] == "billing.py"


def test_explicit_test_symbol_in_a_conventional_test_folder_is_not_lost(tmp_path):
    write(tmp_path, "billing.py", "def charge():\n    return 1\n")
    write(tmp_path, "tests/test_billing.py", "def test_charge_once():\n    assert True\n")
    app = Application(tmp_path)
    brief = app.prepare_change("Fix test_charge_once")
    assert brief["likely_owners"][0]["path"] == "tests/test_billing.py"
    assert brief["likely_owners"][0]["evidence"] == [{"path": "tests/test_billing.py", "line": 1}]


def test_unparsed_source_does_not_claim_zero_functions_or_classes(tmp_path):
    write(tmp_path, "broken.py", "def function_that_cannot_parse(:\n")
    app = Application(tmp_path)
    app.scan()
    broken = modules(app)["broken.py"]
    assert broken.data["parse_status"] == "error"
    assert "function_count" not in broken.data and "class_count" not in broken.data


def test_fact_upgrade_preserves_an_explicitly_saved_annotation(tmp_path, monkeypatch):
    version, parser = discovery.INDEX_VERSION, indexing.parse_module

    def legacy(*args):
        parsed, node, error = parser(*args)
        if node.data.get("test_basis"):
            data = {key: value for key, value in node.data.items() if key != "test_basis"}
            data["is_test"] = False
            node = replace(node, data=data)
            for symbol in parsed.nodes:
                symbol.data["is_test"] = False
        return parsed, node, error

    monkeypatch.setattr(discovery, "INDEX_VERSION", "facts-v8-binary-inputs")
    monkeypatch.setattr(indexing, "parse_module", legacy)
    old = project(tmp_path)
    assert not modules(old)["checks/case.py"].data["is_test"]
    run = WorkflowRunner(old, lambda request, *_a, **_k: answer(request))
    assert run.start("mapping", scope=["checks/case.py"], background=False)["status"] == "completed"
    saved = modules(old)["checks/case.py"].data["annotation"]
    monkeypatch.setattr(discovery, "INDEX_VERSION", version)
    monkeypatch.setattr(indexing, "parse_module", parser)
    new = Application(tmp_path)
    new.scan()
    restored = modules(new)["checks/case.py"]
    assert restored.data["is_test"]
    assert restored.data["annotation_status"] == "current"
    assert restored.data["annotation"] == saved


# Keep the imports, coverage and pytest identities distinct even with a shared clean run.
_ROLES = {
    "case": "value",
    "test_selection": "value",
    "selection_test": "helper",
    "test_bill": "helper",
    "tests.support": "helper",
    "tests.settings": "data",
    "tools.conftest": "value",
}


def _role_files(name):
    key = name.replace(".", "_")
    return (
        f"checks/{name.replace('.', '/')}.py",
        f"billing/limits_{key}_config.py",
        f"tests/test_direct_{key}.py",
        f"tests/test_dynamic_{key}.py",
    )


def _write_role(root, name, change):
    helper, billing, direct, dynamic = _role_files(name)
    write(root, billing, "LIMIT = 1\ndef minimum(): return 1\n")
    source = f"from billing.{Path(billing).stem} import LIMIT\ndef helper():\n    return LIMIT\n"
    if name in {"case", "test_bill"}:
        source = "from conftest import account\n" + source
        source += f"from billing.{Path(billing).stem} import minimum\n"
        source += "def test_charge_once():\n    assert helper() == minimum()\n"
    if change == "data":
        write(root, "offset.txt", "0")
        source += 'from pathlib import Path\nLIMIT += int(Path("offset.txt").read_text())\n'
    write(root, helper, source)
    write(
        root,
        direct,
        f"from checks.{name} import helper\ndef test_direct():\n    assert helper() == 1\n",
    )
    write(
        root,
        dynamic,
        "import importlib\ndef test_dynamic():\n"
        f"    assert importlib.import_module('checks.{name}').helper() == 1\n",
    )


def _role_suite(root, junit, recording=False):
    command = [
        sys.executable,
        "-m",
        "pytest",
        "tests",
        "checks/test_bill.py",
        "-q",
        "-p",
        "no:cacheprovider",
        f"--junitxml={junit}",
    ]
    env = {k: v for k, v in os.environ.items() if not k.startswith("ANAXIGRAPH_")}
    env.update(PYTHONDONTWRITEBYTECODE="1", PYTEST_DISABLE_PLUGIN_AUTOLOAD="1")
    if recording:
        env.update(
            PYTHONPATH=str(Path(recorder.__file__).parent),
            ANAXIGRAPH_ROOT=str(root),
            ANAXIGRAPH_RECORDING=Application(root).start_recording("unit")["manifest"],
            ANAXIGRAPH_READS=str(root.parent / "reads.json"),
            ANAXIGRAPH_TRACE_CHILDREN="0",
            COVERAGE_FILE=str(root.parent / "unit.coverage"),
        )
        command += [
            "-p",
            "pytest_cov",
            "-p",
            "anaxigraph_reads",
            "--cov=billing",
            "--cov=checks",
            "--cov-context=test",
            "--cov-report=",
        ]
    return subprocess.run(command, cwd=root, env=env, capture_output=True, text=True)


@pytest.fixture(scope="module")
def recorded_roles(tmp_path_factory):
    folder = tmp_path_factory.mktemp("roles")
    root = folder / "project"
    write(root, "billing/__init__.py", "")
    write(root, "checks/__init__.py", "")
    write(root, "conftest.py", "def account(): return 1\n")
    for name, change in _ROLES.items():
        _write_role(root, name, change)
    result = _role_suite(root, folder / "unit.xml", recording=True)
    assert result.returncode == 0, result.stdout + result.stderr
    return root


@pytest.mark.parametrize(
    ("scope", "name"),
    [(["."], name) for name in _ROLES]
    + [([".", "checks", "tests"], "case"), (["./", "./checks", "./tests"], "case")],
)
def test_test_roles_keep_dynamic_runtime_consumers(tmp_path, recorded_roles, scope, name):
    root = Path(shutil.copytree(recorded_roles, tmp_path / "project"))
    folder = recorded_roles.parent
    app = Application(root)
    saved = app.record_tests(
        folder / "unit.coverage",
        "unit",
        scope,
        recorded_root=str(recorded_roles),
        junit=[folder / "unit.xml"],
        reads=folder / "reads.json",
    )
    record = json.loads(Path(saved["path"]).read_text())
    assert record["provenance"]["status"] == "verified"
    helper, billing, direct, dynamic = _role_files(name)
    assert record["scope"][0] == "" and billing in record["imports"]
    assert modules(app)[helper].data["is_test"] is True
    assert (helper in record["tests"]) == (name == "test_bill")
    consumers = {direct, dynamic}
    assert consumers <= {record["tests"][i] for i in record["executed"][helper]}
    if _ROLES[name] == "data":
        write(root, "offset.txt", "1")
    elif _ROLES[name] == "helper":
        source = (root / helper).read_text()
        write(root, helper, source.replace("return LIMIT", "return LIMIT + 1"))
    else:
        write(root, billing, (root / billing).read_text().replace("LIMIT = 1", "LIMIT = 2"))
    [selection] = app.tests_for_change()["suites"]
    mutant_report = tmp_path / "mutant.xml"
    mutant = _role_suite(root, mutant_report)
    assert mutant.returncode == 1, mutant.stdout + mutant.stderr
    ran, failures = junit_cases([mutant_report], ".", app._current().snapshot.files)
    assert set(ran) == set(record["tests"])
    if name == "test_bill":
        consumers.add(helper)
    assert set(failures) == consumers
    assert selection["status"] == "selected", selection
    if name in {"test_selection", "selection_test"}:
        consumers.add(helper)  # Keep potential tests too.
    assert set(selection["test_files"]) == consumers


def _billing_project(root):
    write(root, "billing/__init__.py", "")
    write(root, "billing/prices.py", "def price(): return 1\n")
    write(
        root,
        "checks/test_bill.py",
        "from billing.prices import price\ndef test_bill(): assert price() == 1\n",
    )


@pytest.mark.parametrize(
    ("module", "body"),
    [
        ("reporter", "def pytest_runtest_logreport(report): pass\n"),
        (
            "conftest",
            "from pytest import fixture as setup\n@setup(autouse=True)\ndef ready(): return True\n",
        ),
        ("fixtures", "import pytest\n@pytest.fixture(autouse=True)\ndef ready(): return True\n"),
        ("ordinary", "def unused(): pass\n"),
    ],
    ids=["reporter", "conftest", "fixture-plugin", "control"],
)
def test_runner_code_cannot_hide_a_test_without_observed_inputs(tmp_path, module, body):
    root = tmp_path / "project"
    _billing_project(root)
    plugin = f"billing/{module}.py"
    write(root, plugin, body)
    write(root, "conftest.py", f"pytest_plugins = ['billing.{module}']\n")
    write(root, "limits.txt", "1")
    write(
        root,
        "tests/test_read.py",
        "from pathlib import Path\ndef test_read(): assert Path('limits.txt').read_text()\n",
    )
    write(
        root,
        "tests/test_size.py",
        "from pathlib import Path\ndef test_size(): assert Path('limits.txt').stat().st_size == 1\n",
    )
    app = Application(root)
    record = _record_examples(app, tmp_path)
    if module != "ordinary":
        assert set(record["executed"][plugin]) == set(range(3))
        write(root, plugin, body + "\n")
        [changed] = app.tests_for_change()["suites"]
        assert set(changed["test_files"]) == set(record["tests"])
        write(root, plugin, body)
    write(root, "limits.txt", "12")
    [selection] = app.tests_for_change()["suites"]
    _failed_examples(app, tmp_path, {"tests/test_size.py"})
    assert selection["status"] == "selected"
    assert selection["test_files"] == ["tests/test_read.py", "tests/test_size.py"]


def test_reading_unmeasured_code_as_text_does_not_explain_a_dynamic_import(tmp_path):
    root = tmp_path / "project"
    _billing_project(root)
    write(root, "plugins/tax.py", "def tax(): return 1\n")
    write(
        root,
        "tests/test_read.py",
        "from pathlib import Path\ndef test_read(): assert Path('plugins/tax.py').read_text()\n",
    )
    write(
        root,
        "tests/test_use.py",
        "import importlib\nfrom billing.prices import price\n"
        "def test_total(): assert price() + importlib.import_module('plugins.tax').tax() == 2\n",
    )
    app = Application(root)
    record = _record_examples(app, tmp_path)
    assert "plugins/tax.py" in record["unmeasured"]
    assert record["reads"]["opened"]["plugins/tax.py"] == [
        record["tests"].index("tests/test_read.py")
    ]
    write(root, "plugins/tax.py", "def tax(): return 2\n")
    [selection] = app.tests_for_change()["suites"]
    _failed_examples(app, tmp_path, {"tests/test_use.py"})
    assert selection["status"] == "all", selection
    assert set(selection["test_files"]) == set(record["tests"])


def _record_examples(app, folder):
    result = _role_suite(app.root, folder / "unit.xml", recording=True)
    assert result.returncode == 0, result.stdout + result.stderr
    saved = app.record_tests(
        folder / "unit.coverage",
        "unit",
        ["."],
        junit=[folder / "unit.xml"],
        reads=folder / "reads.json",
    )
    record = json.loads(Path(saved["path"]).read_text())
    assert record["provenance"]["status"] == "verified"
    return record


def _failed_examples(app, folder, expected):
    path = folder / "changed.xml"
    result = _role_suite(app.root, path)
    assert result.returncode == 1, result.stdout + result.stderr
    ran, failures = junit_cases([path], ".", app._current().snapshot.files)
    assert len(ran) == 3 and set(failures) == expected
