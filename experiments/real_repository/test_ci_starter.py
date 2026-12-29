"""Review and apply a first workflow in a temporary project without executing its code."""

import hashlib
import subprocess
import sys
import venv

import pytest
import yaml

from anaxigraph.indexing.ci_evidence import capture_ci_evidence

from .ci_starter import DESTINATION, propose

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
        ("<testcase><skipped/></testcase>", False),
        ("<testcase/>", True),
        ("<testcase/><testcase><failure/></testcase>", False),
    ],
)
def test_actual_embedded_report_check_detects_empty_or_broken_runs(root, junit, ok):
    assert apply(root, starter(root)["patch"]).returncode == 0
    job = yaml.safe_load((root / DESTINATION).read_text())["jobs"]["verify"]
    step = next(s["run"] for s in job["steps"] if "junitxml" in s.get("run", ""))
    script = step.split("<<'PY'\n")[1].split("\nPY")[0]
    report = root / "report.xml"
    report.write_text(f"<testsuites><testsuite>{junit}</testsuite></testsuites>")
    result = subprocess.run([sys.executable, "-I", "-", str(report)], input=script, text=True)
    assert result.returncode == (0 if ok else 1)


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
