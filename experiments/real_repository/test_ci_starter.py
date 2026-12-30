"""Review and apply a first workflow in a temporary project without executing its code."""

import hashlib
import os
import subprocess
import sys
import venv

import pytest
import yaml

from anaxigraph.indexing.ci_evidence import capture_ci_evidence

from .ci_starter import DESTINATION, propose
from .conftest import git

PROJECT = """[build-system]
requires = ["setuptools"]
build-backend = "setuptools.build_meta"
[project]
name = "invoice"
version = "0.1.0"
[project.scripts]
invoice = "billing:main"
[dependency-groups]
dev = ["pytest>=8", "ruff"]
[tool.pytest.ini_options]
testpaths = ["tests"]
"""


@pytest.fixture
def root(tmp_path):
    (tmp_path / "pyproject.toml").write_text(PROJECT)
    (tmp_path / "uv.lock").write_text("version = 1\n")
    (tmp_path / "billing.py").write_text('raise RuntimeError("Do not import this")\n')
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests/test_amount.py").write_text("def test_amount(): assert True\n")
    return tmp_path


def starter(root):
    return propose(root, "3.12", "invoice")


def apply(root, patch, *flags):
    return subprocess.run(
        ["git", "apply", *flags, "-"], input=patch, text=True, cwd=root, capture_output=True
    )


def test_proposal_is_read_only_and_refuses_to_replace_local_edits(root):
    before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    plan = starter(root)
    assert plan["status"] == "proposed"
    assert plan["inputs"] == {
        p: hashlib.sha256(before[root / p]).hexdigest() for p in ("uv.lock", "pyproject.toml")
    }
    assert {p: p.read_bytes() for p in root.rglob("*") if p.is_file()} == before
    assert apply(root, plan["patch"], "--check").returncode == 0
    assert apply(root, plan["patch"]).returncode == 0
    path = root / DESTINATION
    saved = path.read_bytes()
    ci = capture_ci_evidence(root, {DESTINATION: hashlib.sha256(saved).hexdigest()})
    assert ci["pipelines"][0]["status"] == "parsed"
    assert starter(root)["status"] == "existing"
    path.write_bytes(saved + b"# keep this change\n")
    assert "patch" not in starter(root)
    assert apply(root, plan["patch"]).returncode != 0
    assert path.read_bytes() == saved + b"# keep this change\n"
    path.write_bytes(saved)
    assert apply(root, plan["patch"], "-R").returncode == 0
    assert not path.exists()


@pytest.mark.parametrize("extra", [False, True])
def test_first_workflow_runs_locked_checks_and_smokes_one_artifact(root, extra):
    if extra:
        (root / "pyproject.toml").write_text(
            PROJECT.replace("[dependency-groups]", "[project.optional-dependencies]").replace(
                ', "ruff"', ""
            )
        )
    assert apply(root, starter(root)["patch"]).returncode == 0
    source = (root / DESTINATION).read_text()
    workflow = yaml.safe_load(source)
    assert workflow["on"] == ["push", "pull_request"]
    assert workflow["permissions"] == {"contents": "read"}
    assert "secrets" not in source and "publish" not in source
    (job,) = workflow["jobs"].values()
    assert job["env"]["UV_PYTHON"] == "3.12"
    checkout, setup, *steps, artifact = job["steps"]
    assert checkout["with"]["persist-credentials"] is False
    assert setup["with"]["python-version"] == "3.12"
    assert artifact["with"]["if-no-files-found"] == "error"
    assert artifact["with"]["path"].endswith("/wheels/*.whl")
    assert all("continue-on-error" not in step and "if" not in step for step in job["steps"])
    commands = [step["run"] for step in steps]
    assert "uv sync --locked --" + ("extra" if extra else "group") + " dev" in commands[0]
    assert ("ruff check" in source) == (not extra)
    tests, build, smoke = commands[-3:]
    assert "pytest" in tests and "uv build --wheel" in build
    assert source.count("uv build") == 1 and "uv pip install" in smoke
    assert smoke.index('cd "$RUNNER_TEMP"') < smoke.index('with_name("invoice")')
    for command in commands:
        subprocess.run(["bash", "-n"], input=command, text=True, check=True)


@pytest.mark.parametrize(
    "junit,ok",
    [
        ("", False),
        ("<testcase/>", False),
        ('<testcase file="tests/test_amount.py"><skipped/></testcase>', False),
        ('<testcase file="tests/test_amount.py"/>', True),
        ('<testcase file="tests/test_amount.py"/><testcase><failure/></testcase>', False),
        ('<testcase file="tests/../billing.py"/>', False),
        ('<testcase file="tests/missing.py"/>', False),
    ],
)
def test_actual_embedded_report_check_detects_empty_or_broken_runs(root, junit, ok):
    assert apply(root, starter(root)["patch"]).returncode == 0
    job = yaml.safe_load((root / DESTINATION).read_text())["jobs"]["verify"]
    step = next(s["run"] for s in job["steps"] if "junitxml" in s.get("run", ""))
    script = step.split("<<'PY'\n")[1].split("\nPY")[0]
    report = root / "report.xml"
    report.write_text(f"<testsuites><testsuite>{junit}</testsuite></testsuites>")
    result = subprocess.run(
        [sys.executable, "-I", "-", str(report)], input=script, text=True, cwd=root
    )
    assert result.returncode == (0 if ok else 1)


def _run_tests(root, step, **options):
    """Exercise the generated pytest and report commands with the local installation."""
    python = root / ".venv/bin/python"
    python.parent.mkdir(parents=True, exist_ok=True)
    python.write_text('#!/bin/sh\nexec "$TEST_PYTHON" "$@"\n')
    python.chmod(0o755)
    return subprocess.run(
        ["bash", "-eo", "pipefail", "-c", step],
        cwd=root,
        env={
            "PATH": str(python.parent) + os.pathsep + os.environ["PATH"],
            "TEST_PYTHON": sys.executable,
            "RUNNER_TEMP": str(root),
            "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
            **options,
        },
        text=True,
        capture_output=True,
        timeout=30,
    )


def _consumer_tests(step):
    # Include setup between the installed metadata check and pytest itself.
    return step.split("\nPY\n", 1)[1].rsplit('test "$(sha256sum', 1)[0]


def _reject_reused_report(root, step, report):
    assert _run_tests(root, step).returncode == 0
    [first] = root.rglob(report)
    before = first.read_bytes()
    version = _run_tests(root, step, PYTEST_ADDOPTS="--version")
    assert version.returncode and "pytest did not write" in version.stderr
    assert first.read_bytes() == before


@pytest.mark.parametrize("required", [[], ["tests/test_amount.py::test_amount"]])
def test_an_earlier_green_report_cannot_stand_in_for_a_new_invocation(root, required):
    plan = propose(root, "3.12", "invoice", required_tests=required)
    assert apply(root, plan["patch"]).returncode == 0
    job = yaml.safe_load((root / DESTINATION).read_text())["jobs"]["verify"]
    step = next(s["run"] for s in job["steps"] if "junitxml" in s.get("run", ""))
    _reject_reused_report(root, step, "tests.xml")
    assert _run_tests(root, step).returncode == 0
    assert len(list(root.rglob("tests.xml"))) == 2


def test_one_pytest_run_must_exercise_both_consumers_of_the_same_schema(root):
    project = root / "pyproject.toml"
    project.write_text(PROJECT.replace('["tests"]', '["tests", "tests_receipts"]'))
    (root / "tests_receipts").mkdir()
    (root / "schema.py").write_text('AMOUNT = "cents"\n')
    (root / "tests/test_amount.py").write_text(
        "from schema import AMOUNT\ndef test_store(): assert {AMOUNT: 42} == {'cents': 42}\n"
    )
    receipt = root / "tests_receipts/test_display.py"
    receipt.write_text(
        "from schema import AMOUNT\ndef test_receipt(): assert {'cents': 42}[AMOUNT] == 42\n"
    )
    assert apply(root, starter(root)["patch"]).returncode == 0
    job = yaml.safe_load((root / DESTINATION).read_text())["jobs"]["verify"]
    [step] = [s["run"] for s in job["steps"] if "junitxml" in s.get("run", "")]
    assert step.count("-m pytest") == 1
    healthy = _run_tests(root, step)
    assert healthy.returncode == 0 and "2 passed" in healthy.stdout
    (root / "schema.py").write_text('AMOUNT = "other_field"\n')
    broken = _run_tests(root, step)
    assert broken.returncode and "2 failed" in broken.stdout
    (root / "schema.py").write_text('AMOUNT = "cents"\n')
    receipt.write_text("import pytest\ndef test_receipt(): pytest.skip('disabled')\n")
    skipped = _run_tests(root, step)
    assert skipped.returncode and "No passing test recorded for tests_receipts" in skipped.stderr
    project.write_text(PROJECT)
    removed = _run_tests(root, step)
    assert removed.returncode and "testpaths changed" in removed.stderr


def test_named_cases_use_the_full_invocation_and_cannot_be_replaced_by_neighbors(root):
    target = root / "tests/test_amount.py"
    first = "tests/test_amount.py::test_amount"
    second = "tests/test_amount.py::TestTax::test_rate[vat]"
    target.write_text(
        "import pytest\n"
        "def test_amount(): pass\n"
        "class TestTax:\n"
        "    @pytest.mark.parametrize('code', ['vat', 'other'])\n"
        "    def test_rate(self, code): pass\n"
        "def test_independent(): pass\n"
    )
    (root / "tests/test_neighbor.py").write_text("def test_amount(): pass\n")
    plan = propose(root, "3.12", "invoice", required_tests=[first, second])
    assert plan["required_tests"] == [first, second]
    assert not (root / DESTINATION).exists()
    assert apply(root, plan["patch"]).returncode == 0
    steps = yaml.safe_load((root / DESTINATION).read_text())["jobs"]["verify"]["steps"]
    step = next(s["run"] for s in steps if s.get("name") == "Run all configured tests")
    assert step.count("-m pytest") == 1
    good = _run_tests(root, step)
    assert good.returncode == 0 and "5 passed" in good.stdout
    original = target.read_text()
    target.write_text(original.replace("def test_amount():", "def other():"))
    missing = _run_tests(root, step)
    assert missing.returncode and first in missing.stderr
    target.write_text(original.replace("TestTax", "TestOther"))
    renamed = _run_tests(root, step)
    assert renamed.returncode and second in renamed.stderr
    target.write_text(original.replace("'vat'", "pytest.param('vat', marks=pytest.mark.skip)"))
    skipped = _run_tests(root, step)
    assert skipped.returncode and second in skipped.stderr
    target.write_text(original)
    (root / "pyproject.toml").write_text(PROJECT + "addopts = \"-k 'not vat'\"\n")
    filtered = _run_tests(root, step)
    assert filtered.returncode and second in filtered.stderr
    (root / "pyproject.toml").write_text(PROJECT)
    target.write_text(original.replace("test_independent(): pass", "test_independent(): assert 0"))
    broken = _run_tests(root, step)
    assert broken.returncode and "test_independent" in broken.stdout
    assert apply(root, plan["patch"], "-R").returncode == 0


@pytest.mark.parametrize(
    "case",
    [
        "tests/no_file.py::test_amount",
        "billing.py::test_amount",
        "tests/../billing.py::test_amount",
        "tests/test_amount.py",
        "tests/test_amount.py::",
        "tests/test_amount.py::test_amount\npass",
        "tests/test_amount.py::test_amount[${{ secrets.TOKEN }}]",
        ".previous/receipt/tests/test_receipt.py::test_receipt",
    ],
)
def test_required_cases_need_simple_ids_within_declared_test_roots(root, case):
    plan = propose(root, "3.12", "invoice", required_tests=[case])
    assert plan["status"] == "needs_input"
    assert "patch" not in plan


def test_duplicate_case_or_a_report_for_a_deleted_file_cannot_prove_a_required_pass(root):
    node = "tests/test_amount.py::test_amount"
    plan = propose(root, "3.12", "invoice", required_tests=[node])
    assert apply(root, plan["patch"]).returncode == 0
    job = yaml.safe_load((root / DESTINATION).read_text())["jobs"]["verify"]
    step = next(s["run"] for s in job["steps"] if "junitxml" in s.get("run", ""))
    check = step.split("<<'PY'\n")[1].split("\nPY")[0]
    target = (
        '<testcase file="tests/test_amount.py" classname="tests.test_amount" name="test_amount"/>'
    )
    report = root / "suite.xml"

    def run(cases):
        report.write_text(f"<testsuite>{cases}</testsuite>")
        return subprocess.run(
            [sys.executable, "-I", "-", str(report)],
            cwd=root,
            input=check,
            capture_output=True,
            text=True,
        )

    assert run(target).returncode == 0
    duplicate = run(target + target)
    assert duplicate.returncode and node in duplicate.stderr
    (root / "tests/test_amount.py").unlink()
    missing = run(target)
    assert missing.returncode and node in missing.stderr


def test_installed_check_reads_the_distribution_and_exercises_its_command(root, tmp_path_factory):
    # A second environment with only the fixture distribution, no package downloads.
    assert apply(root, starter(root)["patch"]).returncode == 0
    job = yaml.safe_load((root / DESTINATION).read_text())["jobs"]["verify"]
    step = next(s["run"] for s in job["steps"] if "uv pip install" in s.get("run", ""))
    program = step.split("<<'PY'\n")[1].split("\nPY")[0]
    isolated = tmp_path_factory.mktemp("installed")
    venv.EnvBuilder(symlinks=True).create(isolated)
    python = isolated / "bin/python"
    site = next(isolated.glob("lib/python*/site-packages"))
    dist = site / "invoice-0.1.0.dist-info"
    dist.mkdir()
    metadata = dist / "METADATA"
    metadata.write_text("Name: invoice\nVersion: 0.1.0\n")
    entry = dist / "entry_points.txt"
    cli = isolated / "bin/invoice"
    cli.write_text('#!/bin/sh\ntest "$1" = --version && echo invoice 0.1.0\n')
    cli.chmod(0o755)

    def check():
        return subprocess.run(
            [python, "-I", "-", root / "pyproject.toml"],
            input=program,
            cwd=isolated,
            text=True,
            capture_output=True,
            timeout=15,
        )

    assert "does not supply" in check().stderr
    entry.write_text("[console_scripts]\ninvoice = billing:main\n")
    assert check().returncode == 0
    cli.write_text("#!/bin/sh\necho invoice 0.0.9\n")
    assert "wrong version" in check().stderr
    metadata.write_text("Name: invoice\nVersion: 0.0.9\n")
    assert "Installed version differs" in check().stderr


@pytest.mark.parametrize(
    "old,new",
    [
        ("[build-system]", "[other]"),
        ('"pytest>=8"', '"pytest-cov"'),
        ('["tests"]', '["missing"]'),
        ('["tests"]', "[]"),
        ('["tests"]', '["tests", "tests/test_amount.py"]'),
        ('["tests"]', '["tests", "./tests/"]'),
        ("[project.scripts]", "[other]"),
        ('version = "0.1.0"', 'dynamic = ["version"]'),
        (
            "[tool.pytest.ini_options]",
            "[tool.uv.workspace]\nmembers = ['pkg']\n[tool.pytest.ini_options]",
        ),
        ("[project]", "broken = ["),
    ],
)
def test_ambiguous_scope_or_missing_declarations_do_not_generate_a_workflow(root, old, new):
    (root / "pyproject.toml").write_text(PROJECT.replace(old, new))
    result = starter(root)
    assert result["status"] == "needs_input" and "patch" not in result


@pytest.mark.parametrize("path", [".github/workflows/a.yml", ".gitlab-ci.yml", "Jenkinsfile"])
def test_existing_ci_takes_precedence_even_if_unparseable(root, path):
    (root / path).parent.mkdir(exist_ok=True, parents=True)
    (root / path).write_text("[")
    assert starter(root)["status"] == "existing"


def test_missing_lock_or_linked_directory_cannot_receive_a_patch(root):
    (root / ".github").symlink_to(root / "tests", target_is_directory=True)
    assert "patch" not in starter(root)
    (root / ".github").unlink()
    (root / "uv.lock").unlink()
    assert "patch" not in starter(root)


def test_untrusted_names_cannot_supply_workflow_expressions_or_shell_commands(root):
    for value in ("${{ secrets.TOKEN }}", "x;exit 0", "../../bin/tool", "name\nnext"):
        key = '"' + value.replace("\n", "\\n") + '"'
        (root / "pyproject.toml").write_text(PROJECT.replace("invoice =", key + " ="))
        assert "patch" not in propose(root, "3.12", value)
        assert "patch" not in propose(root, value, "invoice")


def test_testpaths_cannot_insert_runner_expressions_even_when_the_directory_exists(root):
    path = "${{ secrets.TOKEN }}"
    (root / path).mkdir()
    (root / path / "test_suite.py").write_text("def test_case(): pass\n")
    (root / "pyproject.toml").write_text(PROJECT.replace('"tests"', f'"{path}"'))
    assert starter(root)["status"] == "needs_input"


@pytest.fixture
def receipt(root):
    child = root / "receipt"
    (child / "tests").mkdir(parents=True)
    (child / "pyproject.toml").write_text(
        PROJECT.replace(
            'name = "invoice"', 'name = "sales_receipt"\ndependencies = ["Invoice>=0.1"]'
        )
        .replace('[project.scripts]\ninvoice = "billing:main"\n', "")
        .replace('testpaths = ["tests"]', 'testpaths = ["tests"]\npythonpath = ["../src"]')
    )
    (child / "uv.lock").write_text("version = 1\n")
    (child / "tests/test_receipt.py").write_text("def test_receipt(): pass\n")
    return child


def test_package_changes_interrupt_the_original_workflow_before_installation(root):
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "add", "."], cwd=root, check=True)
    assert apply(root, starter(root)["patch"]).returncode == 0
    steps = yaml.safe_load((root / DESTINATION).read_text())["jobs"]["verify"]["steps"]
    install = next(s["run"] for s in steps if "pip install uv==" in s.get("run", ""))
    guard = install.split("python -m pip install", 1)[0]
    subprocess.run(["bash", "-e", "-c", guard], cwd=root, check=True)
    manifest = root / "pyproject.toml"
    manifest.write_text(PROJECT.replace('name = "invoice"', 'name = "new-package"'))
    changed = subprocess.run(["bash", "-e", "-c", guard], cwd=root, text=True, capture_output=True)
    assert changed.returncode and "Expected invoice in pyproject.toml" in changed.stderr
    manifest.write_text(PROJECT)
    (root / "other").mkdir()
    (root / "other/pyproject.toml").write_text(PROJECT)
    subprocess.run(["git", "add", "other"], cwd=root, check=True)
    result = subprocess.run(["bash", "-e", "-c", guard], cwd=root, text=True, capture_output=True)
    assert result.returncode and "Review required consumers" in result.stderr


def test_installed_consumer_ignores_local_sources_and_keeps_its_own_obligations(root, receipt):
    assert starter(root)["status"] == "needs_input"
    plan = propose(root, "3.12", "invoice", consumer="receipt")
    assert plan["inputs"] == {
        p: hashlib.sha256((root / p).read_bytes()).hexdigest()
        for p in ("pyproject.toml", "uv.lock", "receipt/pyproject.toml", "receipt/uv.lock")
    }
    assert apply(root, plan["patch"]).returncode == 0
    steps = yaml.safe_load((root / DESTINATION).read_text())["jobs"]["verify"]["steps"]
    smoke, consumer, upload = steps[-3:]
    assert upload["uses"].startswith("actions/upload-artifact")
    assert "wheel.sha256" in smoke["run"]
    step = consumer["run"]
    assert "--locked --no-editable --no-install-package invoice" in step
    assert "uv pip check" in step and "ruff check" in step
    assert step.index("uv pip install") < step.index("-m pytest") < step.rindex("sha256sum")
    subprocess.run(["bash", "-n"], input=step, text=True, check=True)

    # A pytest pythonpath can make a missing wheel file appear to be present.
    (root / "src").mkdir()
    (root / "src/checkout_only.py").write_text("amount = 5\n")
    test = receipt / "tests/test_receipt.py"
    test.write_text("from checkout_only import amount\ndef test_receipt(): assert amount == 5\n")
    script = _consumer_tests(step)
    assert _run_tests(receipt, script.replace(" -o pythonpath=", "")).returncode == 0
    broken = _run_tests(receipt, script)
    assert broken.returncode and "No module named 'checkout_only'" in broken.stdout
    test.write_text("def test_receipt(): assert True\n")
    assert _run_tests(receipt, script).returncode == 0
    test.write_text("import pytest\ndef test_receipt(): pytest.skip('off')\n")
    skipped = _run_tests(receipt, script)
    assert skipped.returncode and "No passing test recorded for tests" in skipped.stderr
    assert apply(root, plan["patch"], "-R").returncode == 0


def test_installed_metadata_and_final_wheel_are_checked_even_after_passing_tests(root, receipt):
    plan = propose(root, "3.12", "invoice", consumer="receipt")
    assert apply(root, plan["patch"]).returncode == 0
    steps = yaml.safe_load((root / DESTINATION).read_text())["jobs"]["verify"]["steps"]
    step = steps[-2]["run"]
    installed = receipt / "sales_receipt-0.1.dist-info"
    installed.mkdir()
    metadata = installed / "METADATA"
    program = step.split("<<'PY'\n", 1)[1].split("\nPY", 1)[0]
    for requirement, ok in [
        ("Invoice>=0.1", True),
        ("another", False),
        ("invoice; extra=='dev'", False),
    ]:
        metadata.write_text(f"Name: sales-receipt\nVersion: 0.1\nRequires-Dist: {requirement}\n")
        check = subprocess.run(
            [sys.executable, "-I", "-", str(receipt)],
            input="import sys\nsys.path.insert(0, sys.argv[1])\n" + program,
            capture_output=True,
            text=True,
        )
        assert (check.returncode == 0) is ok
        if not ok:
            assert "lost its required dependency" in check.stderr

    wheel = root / "wheels/invoice.whl"
    wheel.parent.mkdir()
    wheel.write_bytes(b"tested")
    digest = hashlib.sha256(wheel.read_bytes()).hexdigest() + "  " + str(wheel)
    check_wheel = step.rsplit("\nPY\n", 1)[1]
    for content, ok in [(b"tested", True), (b"changed", False)]:
        wheel.write_bytes(content)
        result = subprocess.run(
            ["bash", "-eo", "pipefail", "-c", check_wheel],
            env={"PATH": os.environ["PATH"], "RUNNER_TEMP": str(root), "digest": digest},
            capture_output=True,
            text=True,
        )
        assert (result.returncode == 0) is ok
        if not ok:
            assert "tested wheel changed" in result.stderr


def test_consumer_needs_its_own_lock_and_unconditional_dependency(root, receipt):
    def plan(name="receipt"):
        return propose(root, "3.12", "invoice", consumer=name)

    for folder in ["", "../receipt", "receipt/.", "receipt\nnext", "other", "receipt;exit"]:
        assert plan(folder)["status"] == "needs_input"
    manifest = receipt / "pyproject.toml"
    saved = manifest.read_text()
    for old, new in [
        ("Invoice>=0.1", "Invoice-archive"),
        ("Invoice>=0.1", "Invoice; python_version < '3.10'"),
        ("sales_receipt", "invoice"),
        ("sales_receipt", "name$()"),
        ("pytest>=8", "pytest-cov"),
        ('["tests"]', '["../tests"]'),
    ]:
        manifest.write_text(saved.replace(old, new))
        assert plan()["status"] == "needs_input"
    manifest.write_text(saved)
    (receipt / "uv.lock").unlink()
    assert "receipt" in plan()["reason"]


def _commit(root):
    git(root, "add", ".")
    git(root, "commit", "-qm", "Save receipt")
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()


def test_previous_consumer_keeps_its_own_testpaths_lock_and_revision(root, receipt):
    git(root, "init", "-q")
    previous = _commit(root)
    manifest = receipt / "pyproject.toml"
    manifest.write_text(manifest.read_text().replace('"tests"', '"checks"').replace(', "ruff"', ""))
    (receipt / "tests").rename(receipt / "checks")
    current = _commit(root)
    plan = propose(root, "3.12", "invoice", consumer="receipt", consumer_baseline=previous)
    assert plan["revision"] == current and plan["consumer_baseline"] == previous
    assert not (root / ".previous").exists()
    assert apply(root, plan["patch"]).returncode == 0
    steps = yaml.safe_load((root / DESTINATION).read_text())["jobs"]["verify"]["steps"]
    new, reserve, checkout, verify, old, upload = steps[-6:]
    assert checkout["with"] == {"persist-credentials": False, "path": ".previous", "ref": previous}
    assert upload["uses"].startswith("actions/upload-artifact")
    assert "expected = ['checks']" in new["run"] and "ruff check" not in new["run"]
    assert "expected = ['tests']" in old["run"] and "ruff check" in old["run"]
    assert 'cd ".previous/receipt"' in old["run"] and "previous-consumer.xml" in old["run"]
    for step in (old, new):
        assert "uv sync --locked --no-editable --no-install-package invoice" in step["run"]
        assert step["run"].count("sha256sum") == 2
        subprocess.run(["bash", "-n"], input=step["run"], text=True, check=True)

    def run(step):
        return subprocess.run(["bash", "-eo", "pipefail", "-c", step["run"]], cwd=root).returncode

    assert run(reserve) == 0 and run(verify) != 0
    git(root, "clone", "-q", "--no-hardlinks", ".", ".previous")
    assert run(reserve) != 0 and run(verify) != 0
    git(root / ".previous", "checkout", "--detach", "-q", previous)
    assert run(verify) == 0


def test_named_checks_stay_with_the_reviewed_consumer_and_revision(root, receipt):
    git(root, "init", "-q")
    file = receipt / "tests/test_receipt.py"
    previous = _commit(root)
    file.rename(file.with_name("test_new.py"))
    _commit(root)
    current = "receipt/tests/test_new.py::test_receipt"
    earlier = ".previous/receipt/tests/test_receipt.py::test_receipt"

    def plan(*cases):
        return propose(
            root,
            "3.12",
            "invoice",
            consumer="receipt",
            consumer_baseline=previous,
            required_tests=list(cases),
        )

    assert plan(earlier.removeprefix(".previous/"))["status"] == "needs_input"
    assert plan(".previous/" + current)["status"] == "needs_input"
    patch = plan(current, earlier)["patch"]
    assert apply(root, patch).returncode == 0
    steps = yaml.safe_load((root / DESTINATION).read_text())["jobs"]["verify"]["steps"]
    consumers = [
        step["run"] for step in steps if step.get("name", "").startswith("Test the installed")
    ]
    git(root, "clone", "-q", "--no-hardlinks", ".", ".previous")
    git(root / ".previous", "checkout", "--detach", "-q", previous)
    for node, step in zip((current, earlier), consumers, strict=True):
        target = root / node.partition("::")[0]
        folder = target.parents[1]
        assert step.count(".venv/bin/python -I -m pytest") == 1
        test = _consumer_tests(step)
        report = "consumer.xml" if node == current else "previous-consumer.xml"
        _reject_reused_report(folder, test, report)
        target.write_text("def test_unrelated(): pass\n")
        result = _run_tests(folder, test)
        assert result.returncode and node in result.stderr
    assert apply(root, patch, "-R").returncode == 0


def test_check_required_files_as_soon_as_their_checkout_is_available(root, receipt):
    git(root, "init", "-q")
    space = root / "tests/paid bills.py"
    space.write_text("def test_paid(): pass\n")
    previous = _commit(root)
    current = "receipt/tests/test_receipt.py"
    old = ".previous/" + current
    plan = propose(
        root,
        "3.12",
        "invoice",
        consumer="receipt",
        consumer_baseline=previous,
        required_tests=[
            "tests/paid bills.py::test_paid",
            current + "::test_receipt",
            old + "::test_receipt",
        ],
    )
    assert apply(root, plan["patch"]).returncode == 0
    steps = yaml.safe_load((root / DESTINATION).read_text())["jobs"]["verify"]["steps"]
    commands = {s["name"]: s["run"] for s in steps if "run" in s}
    early = commands["Install locked dependencies"].split("python -m pip install", 1)[0]
    pinned = commands["Verify the consumer revision"]

    def run(command):
        return subprocess.run(
            ["bash", "-eo", "pipefail", "-c", command], cwd=root, capture_output=True, text=True
        )

    # The previous checkout does not exist yet during the first check.
    assert run(early).returncode == 0
    git(root, "clone", "-q", "--no-hardlinks", ".", ".previous")
    assert run(pinned).returncode == 0
    for relative, command in [("tests/paid bills.py", early), (current, early), (old, pinned)]:
        path = root / relative
        saved = path.read_bytes()
        path.unlink()
        missing = run(command)
        assert missing.returncode and relative in missing.stderr
        path.symlink_to(root / "tests/test_amount.py")
        linked = run(command)
        assert linked.returncode and relative in linked.stderr
        path.unlink()
        path.write_bytes(saved)
        assert run(command).returncode == 0
    assert apply(root, plan["patch"], "-R").returncode == 0


def test_consumer_baseline_refuses_an_unknown_or_unreviewed_revision(root, receipt):
    git(root, "init", "-q")
    old = _commit(root)
    (receipt / "change.py").write_text("pending = True\n")
    later = _commit(root)
    git(root, "checkout", "--detach", "-q", old)

    def plan(revision, folder="receipt"):
        return propose(root, "3.12", "invoice", consumer=folder, consumer_baseline=revision)

    for ref in ["", "HEAD", old[:12], "0" * 40, later, old + "\n", "../checkout"]:
        assert plan(ref)["status"] == "needs_input"
    assert plan(old, None)["status"] == "needs_input"
    (root / ".previous").mkdir()
    assert "already in use" in plan(old)["reason"]


@pytest.mark.parametrize("problem", ["lock", "name", "dependency", "manifest", "large", "nested"])
def test_current_consumer_cannot_supply_missing_or_incompatible_old_inputs(root, receipt, problem):
    git(root, "init", "-q")
    good = _commit(root)
    manifest = receipt / "pyproject.toml"
    if problem == "lock":
        (receipt / "uv.lock").unlink()
    elif problem == "name":
        manifest.write_text(manifest.read_text().replace("sales_receipt", "other"))
    elif problem == "dependency":
        manifest.write_text(manifest.read_text().replace("Invoice>=0.1", "another"))
    elif problem == "manifest":
        manifest.rename(receipt / "metadata.toml")
        manifest.symlink_to("metadata.toml")
    elif problem == "large":
        manifest.write_text(manifest.read_text() + "#" * 65536)
    else:
        (receipt / "package.json").write_text("{}")
    bad = _commit(root)
    git(root, "restore", "--source", good, "--staged", "--worktree", "receipt")
    _commit(root)
    for ref, status in [(good, "proposed"), (bad, "needs_input")]:
        plan = propose(root, "3.12", "invoice", consumer="receipt", consumer_baseline=ref)
        assert plan["status"] == status
