"""Compare ownership candidates without mutating the map or the original checkout."""

import subprocess

import pytest

from anaxigraph.application import Application

from .conftest import git
from .owner_candidates import compare, replay


def test_only_a_resolved_library_import_can_add_an_owner(tmp_path):
    library = tmp_path / "test_record.py"
    library.write_text(
        "def calculate():\n    def test_of(value): return value\n    return 'quasar'\n"
    )
    (tmp_path / "test_other.py").write_text("def nearby(): return 'quasar'\n")
    caller = tmp_path / "billing.py"
    caller.write_text("from test_record import calculate\n")
    app = Application(tmp_path)
    before = app.prepare_change("quasar")
    assert before["likely_owners"] == []
    row = compare(app, "quasar")
    assert row["brief"] == row["search"] == []
    assert row["library"] == row["library_search"] == row["libraries"] == [library.name]
    assert app.prepare_change("quasar")["likely_owners"] == []
    assert compare(app, "Fix test_other.py")["library"][0] == "test_other.py"
    caller.write_text("from absent import calculate\n")
    after = compare(app, "quasar")
    assert after["imported"] == after["library"] == after["library_search"] == []


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("test_billing.py", "def test_invoice(): pass"),
        ("test_billing.py", "class TestBilling:\n    def test_invoice(self): pass"),
        ("tests/test_billing.py", "def invoice(): pass"),
        ("conftest.py", "def invoice(): pass"),
    ],
)
def test_importing_a_test_or_fixture_is_insufficient(tmp_path, path, body):
    source = tmp_path / path
    source.parent.mkdir(exist_ok=True)
    source.write_text(body + "\n# quasar\n")
    name = path.removesuffix(".py").replace("/", ".")
    (tmp_path / "demo.py").write_text(f"import {name}\n")
    app = Application(tmp_path)
    row = compare(app, "quasar")
    assert row["imported"] == row["any_import"] == [path]
    assert row["libraries"] == row["library"] == row["library_search"] == []
    explicit = compare(app, f"Fix {path}")
    assert explicit["brief"][0] == explicit["library"][0] == path


def test_import_from_another_test_is_not_application_evidence(tmp_path):
    (tmp_path / "test_one.py").write_text("def invoice(): pass\n")
    (tmp_path / "test_two.py").write_text("from test_one import invoice\n")
    assert compare(Application(tmp_path), "invoice")["imported"] == []


def test_replay_uses_only_the_parent_and_preserves_dirty_files(tmp_path):
    git(tmp_path, "init", "-q")
    package = tmp_path / "package"
    package.mkdir()
    library = package / "test_record.py"
    library.write_text("def balance(): return 0\n")
    caller = tmp_path / "app.py"
    caller.write_text("from package.test_record import balance\n")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "Initial")
    parent = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=tmp_path, text=True).strip()
    caller.write_text("raise RuntimeError('must not run')\n")
    library.write_text("def balance(): return 1\n")
    (package / "new.py").write_text("def balance(): pass\n")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "Improve balance")
    caller.write_text("# Work in progress\n")
    [row] = replay(tmp_path, "package", "HEAD", 1)
    assert row["parent"] == parent
    assert row["targets"] == row["libraries"] == ["package/test_record.py"]
    assert row["library"][0] == "package/test_record.py"
    assert caller.read_text() == "# Work in progress\n"
    assert library.read_text() == "def balance(): return 1\n"
    assert not (tmp_path / ".anaxigraph-v2").exists()
    assert list(replay(tmp_path, "package", parent, 2)) == []


def test_check_replay_hides_new_tests_and_new_names_until_scoring(tmp_path):
    git(tmp_path, "init", "-q")
    package = tmp_path / "pkg"
    package.mkdir()
    source = package / "price.py"
    source.write_text("def cost(): return 1\n")
    previous = tmp_path / "test_existing.py"
    previous.write_text("def test_dollars(): pass\n")
    helper = tmp_path / "test_helper.py"
    helper.write_text("def helper(): pass\n")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "Initial")
    source.write_text("def cost(): return 2\n")
    previous.write_text("def test_centimes(): pass\n")
    (tmp_path / "test_centimes.py").write_text("def test_centimes(): pass\n")
    helper.write_text("def test_centimes(): pass\n")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "Handle centimes")
    [plain] = replay(tmp_path, "pkg", "HEAD", 1)
    [row] = replay(tmp_path, "pkg", "HEAD", 1, checks=True)
    checks = row.pop("checks")
    assert row == plain
    assert checks["targets"] == ["test_existing.py"]
    assert checks["names"] == checks["linked_first"] == checks["linked_any"] == []
    assert checks["planned"] == []
