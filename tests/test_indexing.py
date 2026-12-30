from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

import pytest

from anaxigraph.indexing import IndexSession, capture_sources, discovery, index


def write(root: Path, relative: str, content: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


def repository(root: Path) -> None:
    git(root, "init", "-q")
    git(root, "config", "user.email", "fixture@example.test")
    git(root, "config", "user.name", "Fixture")


def test_type_aliases_have_a_public_interface_on_parsers_that_understand_them(tmp_path):
    def read(public="list[T]", private="int", declaration=""):
        write(
            tmp_path,
            "prices.py",
            f"{declaration}\ntype Prices[T] = {public}\ntype _Hidden = {private}\n"
            "class Invoice:\n    type Currency = str\n"
            "raise RuntimeError('never import')\n",
        )
        graph = index(tmp_path)
        return next(node.data for node in graph.nodes if node.kind == "module")

    first = read()
    if sys.version_info < (3, 12):
        assert first["parse_status"] == "error"
        return
    assert first["parse_status"] == "parsed"
    assert first["public_surface"]["names"] == ["Invoice", "Prices"]
    assert first["interface_fingerprint"] != read(public="set[T]")["interface_fingerprint"]
    assert first["interface_fingerprint"] == read(private="float")["interface_fingerprint"]
    declared = "__all__ = ['_Hidden']"
    exported = read(declaration=declared)["interface_fingerprint"]
    assert exported == read(public="set[T]", declaration=declared)["interface_fingerprint"]
    assert exported != read(private="float", declaration=declared)["interface_fingerprint"]


def test_relative_imports_calls_nested_symbols_and_tests(tmp_path):
    write(tmp_path, "src/billing/__init__.py", "")
    write(
        tmp_path,
        "src/billing/service.py",
        'def fetch(tenant: str) -> list:\n    """Return this tenant records."""\n    return []\n',
    )
    write(
        tmp_path,
        "src/billing/export.py",
        "from .service import fetch\n\ndef export(tenant):\n    def format_rows(rows):\n        return str(rows)\n    return format_rows(fetch(tenant))\n",
    )
    write(
        tmp_path,
        "tests/test_export.py",
        "from billing.export import export\ndef test_export():\n    assert export('a') == '[]'\n",
    )
    graph = index(tmp_path)
    ids = {n.id for n in graph.nodes}
    assert "symbol:src/billing/export.py#export.format_rows" in ids
    assert any(
        e.kind == "calls"
        and e.source == "symbol:src/billing/export.py#export"
        and e.target == "symbol:src/billing/service.py#fetch"
        and e.resolution == "resolved"
        for e in graph.edges
    )
    assert any(
        e.kind == "tests" and e.target == "symbol:src/billing/export.py#export" for e in graph.edges
    )
    module = next(n for n in graph.nodes if n.id == "module:src/billing/export.py")
    assert module.data["function_count"] == 2
    assert module.data["loc"] > 0
    function = next(n for n in graph.nodes if n.id.endswith("service.py#fetch"))
    assert function.data["signature"] == "fetch(tenant: str) -> list"
    assert function.data["docstring"] == "Return this tenant records."
    assert all(e.source in ids and e.target in ids for e in graph.edges)


def test_shadowed_parameter_and_dynamic_dispatch_are_not_claimed_resolved(tmp_path):
    write(
        tmp_path,
        "app.py",
        "def send():\n    pass\n\ndef use(send, provider):\n    send()\n    provider.run()\n\nclass Base:\n    def run(self):\n        self.other()\n    def other(self):\n        pass\n",
    )
    graph = index(tmp_path)
    calls = [e for e in graph.edges if e.kind == "calls"]
    assert not any(e.source.endswith("#use") and e.target == "symbol:app.py#send" for e in calls)
    assert any(e.source.endswith("#use") and e.resolution == "unresolved" for e in calls)
    assert any(e.target.endswith("#Base.other") and e.resolution == "ambiguous" for e in calls)


def test_git_exclusions_cache_and_unchanged_scans_keep_identity(tmp_path):
    repository(tmp_path)
    write(tmp_path, "app.py", "def live():\n    return 1\n")
    write(tmp_path, ".gitignore", "runtime/\n")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "initial")
    first = index(tmp_path)
    assert first.snapshot.dirty is False
    write(tmp_path, "runtime/huge.py", "not parsed")
    write(tmp_path, ".anaxigraph-v2/index.db", "cache")
    write(tmp_path, "anaxigraph/record.json", '{"format":"anaxigraph-record-v3"}')
    write(tmp_path, "anaxigraph/manifest.json", "portable")
    second = index(tmp_path)
    assert second.snapshot.id == first.snapshot.id
    assert second.snapshot.dirty is False
    assert not any("runtime" in n.path for n in second.nodes)
    assert index(tmp_path).snapshot.id == first.snapshot.id
    write(tmp_path, "new.py", "pass\n")
    assert index(tmp_path).snapshot.dirty is True
    assert index(tmp_path).snapshot.id != first.snapshot.id


def test_content_change_staged_change_and_clone_path_change_identity(tmp_path):
    root = tmp_path / "first"
    root.mkdir()
    repository(root)
    write(root, "app.py", "value = 1\n")
    git(root, "add", ".")
    git(root, "commit", "-qm", "initial")
    baseline = index(root)
    write(root, "app.py", "value = 2\n")
    changed = index(root)
    assert changed.snapshot.files["app.py"] == hashlib.sha256(b"value = 2\n").hexdigest()
    assert changed.snapshot.id != baseline.snapshot.id
    git(root, "add", "app.py")
    assert index(root).snapshot.dirty
    clone = tmp_path / "second"
    subprocess.run(["git", "clone", "-q", str(root), str(clone)], check=True)
    assert index(clone).snapshot.id != baseline.snapshot.id
    worktree = tmp_path / "linked"
    git(root, "worktree", "add", "--detach", str(worktree))
    assert index(worktree).snapshot.root == str(worktree.resolve())
    assert index(worktree).snapshot.id != baseline.snapshot.id


def test_parse_failure_encoding_and_unsupported_language_coverage(tmp_path):
    write(tmp_path, "bad.py", "def broken(:\n")
    write(tmp_path, "frontend.ts", "export const value = 1")
    write(tmp_path, "broken.ts", "export function half( {\n")
    write(tmp_path, "native.swift", "let value = 1\n")
    (tmp_path / "latin.py").write_bytes(b"# coding: latin-1\nname = 'caf\xe9'\n")
    graph = index(tmp_path)
    module = next(n for n in graph.nodes if n.path == "bad.py")
    assert module.data["parse_status"] == "error"
    assert any("SyntaxError" in diagnostic for diagnostic in graph.diagnostics)
    script = next(n for n in graph.nodes if n.path == "frontend.ts")
    assert script.kind == "module" and script.data["language"] == "typescript"
    # A script with syntax errors keeps the facts that could be recovered, and says so.
    assert any(d.startswith("broken.ts: syntax errors") for d in graph.diagnostics)
    assert any(n.path == "broken.ts" and n.kind == "module" for n in graph.nodes)
    # Another language is inventory only: fingerprinted, never read.
    assert "native.swift" in graph.snapshot.files
    assert not any(n.path == "native.swift" for n in graph.nodes)
    assert any(n.path == "latin.py" for n in graph.nodes)


def test_binary_script_stays_an_input_without_supplying_symbols_or_calls(tmp_path):
    costs = tmp_path / "costs.js"
    code = b"export function tax(amount) { return amount / 5; }"
    costs.write_bytes(code)
    write(
        tmp_path,
        "pay.js",
        'import { tax } from "./costs.js"; export function pay(x) { return tax(x); }',
    )
    session = IndexSession(tmp_path)
    target = "symbol:costs.js#tax"

    def calls_tax(graph):
        return any(edge.kind == "calls" and edge.target == target for edge in graph.edges)

    assert calls_tax(session.scan())
    for data in (b"\x00" + code, b"\x01\x00" + code):
        costs.write_bytes(data)
        graph = session.scan()
        assert graph.snapshot.files["costs.js"] == hashlib.sha256(data).hexdigest()
        assert not any(node.path == "costs.js" for node in graph.nodes)
        assert not calls_tax(graph)
    costs.write_bytes(code)
    assert calls_tax(session.scan())


def test_source_is_never_executed_and_large_inputs_are_explicit(tmp_path):
    marker = tmp_path / "executed"
    write(
        tmp_path,
        "danger.py",
        f"from pathlib import Path\nPath({str(marker)!r}).write_text('wrong')\n",
    )
    write(tmp_path, "large.py", "x" * 2_000_001)
    write(tmp_path, "skip/hidden.py", "pass")
    graph = index(tmp_path, excluded=("skip/",))
    assert not marker.exists()
    assert "skip/hidden.py" not in graph.snapshot.files
    assert "large.py" not in graph.snapshot.files
    assert any(
        "large.py" in diagnostic and "not analyzed" in diagnostic
        for diagnostic in graph.diagnostics
    )


def test_same_package_in_nested_projects_does_not_cross_resolve(tmp_path):
    write(tmp_path, "src/pkg/worker.py", "def run():\n    pass\n")
    write(tmp_path, "src/pkg/app.py", "from pkg.worker import run\nrun()\n")
    write(tmp_path, "new/src/pkg/worker.py", "def run():\n    pass\n")
    write(tmp_path, "new/src/pkg/app.py", "from pkg.worker import run\nrun()\n")
    graph = index(tmp_path)
    assert any(
        e.kind == "calls"
        and e.source == "module:src/pkg/app.py"
        and e.target == "symbol:src/pkg/worker.py#run"
        for e in graph.edges
    )
    assert any(
        e.kind == "calls"
        and e.source == "module:new/src/pkg/app.py"
        and e.target == "symbol:new/src/pkg/worker.py#run"
        for e in graph.edges
    )


def test_callback_references_and_class_lexical_scope_are_honest(tmp_path):
    write(
        tmp_path,
        "app.py",
        "def callback():\n    pass\n\nregistry = {'event': callback}\n\nclass Service:\n    def action(self):\n        callback()\n    def callback(self):\n        pass\n",
    )
    graph = index(tmp_path)
    assert any(
        e.kind == "references"
        and e.source == "module:app.py"
        and e.target == "symbol:app.py#callback"
        for e in graph.edges
    )
    assert any(
        e.kind == "calls"
        and e.source == "symbol:app.py#Service.action"
        and e.target == "symbol:app.py#callback"
        for e in graph.edges
    )
    assert not any(
        e.kind == "calls"
        and e.source == "symbol:app.py#Service.action"
        and e.target == "symbol:app.py#Service.callback"
        for e in graph.edges
    )


def test_unknown_instances_are_scoped_and_arguments_are_not_graph_names(tmp_path):
    write(
        tmp_path,
        "app.py",
        "def first(provider):\n    provider.run()\ndef second(provider):\n    provider.run()\nFactory('private-value').run()\n",
    )
    graph = index(tmp_path)
    targets = {
        e.target for e in graph.edges if e.kind == "calls" and e.source.startswith("symbol:")
    }
    assert len(targets) == 2
    assert not any("private-value" in n.id or "private-value" in n.name for n in graph.nodes)


def test_metadata_is_bounded_without_truncating_source_or_coverage(tmp_path):
    arguments = ", ".join(f"argument_{number}" for number in range(70))
    source = f"def work({arguments}):\n    return 1\n"
    write(tmp_path, "app.py", source)
    graph = index(tmp_path)
    function = next(node for node in graph.nodes if node.kind == "function")
    assert len(function.data["signature"]) <= 500
    assert len(function.data["parameters"]) == 50
    assert function.data["parameter_count"] == 70
    assert {"signature", "parameters"} <= set(function.data["truncated_fields"])
    assert graph.snapshot.files["app.py"] == hashlib.sha256(source.encode()).hexdigest()
    assert next(node for node in graph.nodes if node.kind == "module").data["function_count"] == 1


def test_large_default_literal_is_only_truncated_in_display_metadata(tmp_path):
    source = "def work(value=" + repr("x" * 5000) + "):\n    return value\n"
    write(tmp_path, "app.py", source)
    graph = index(tmp_path)
    function = next(node for node in graph.nodes if node.kind == "function")
    assert len(function.data["signature"]) == 500
    assert "signature" in function.data["truncated_fields"]
    assert graph.snapshot.files["app.py"] == hashlib.sha256(source.encode()).hexdigest()


def test_module_symbol_and_submodule_imports_preserve_resolution_and_unknown_members(tmp_path):
    write(tmp_path, "src/pkg/__init__.py", "")
    write(tmp_path, "src/pkg/sub.py", "def work(value):\n    return value\n")
    write(
        tmp_path,
        "src/pkg/app.py",
        "from pkg import sub as member\nimport pkg.sub\nimport pkg.sub as direct\n"
        "from pkg.sub import work as imported\n\ndef use():\n"
        "    member.work(1)\n    pkg.sub.work(1)\n    direct.work(1)\n"
        "    imported(1)\n    direct.unknown()\n",
    )

    graph = index(tmp_path)
    calls = [
        edge
        for edge in graph.edges
        if edge.kind == "calls" and edge.source == "symbol:src/pkg/app.py#use"
    ]

    resolved = [edge for edge in calls if edge.resolution == "resolved"]
    assert len(resolved) == 4
    assert {edge.target for edge in resolved} == {"symbol:src/pkg/sub.py#work"}
    unknown = [edge for edge in calls if edge.resolution == "unresolved"]
    assert len(unknown) == 1
    assert unknown[0].target.startswith("external:")


@pytest.mark.parametrize(
    ("raw", "decoded"),
    [
        (b"value = 'plain UTF-8'\n", "value = 'plain UTF-8'\n"),
        (b"# coding: latin-1\nvalue = 'caf\xe9'\n", "# coding: latin-1\nvalue = 'caf\xe9'\n"),
        (b"# coding: cp1252\nvalue = '\x80'\n", "# coding: cp1252\nvalue = '\u20ac'\n"),
        (b"\xef\xbb\xbfvalue = 1\n", "value = 1\n"),
    ],
)
def test_source_capture_preserves_full_source_and_python_encoding(tmp_path, raw, decoded):
    (tmp_path / "app.py").write_bytes(raw)
    fingerprints = {"app.py": hashlib.sha256(raw).hexdigest()}

    assert capture_sources(tmp_path, ["app.py"], fingerprints) == {"app.py": decoded}


def test_only_python_sources_honor_python_encoding_comments(tmp_path):
    source = "# coding: latin-1\nname: café\n"
    (tmp_path / "workflow.yml").write_text(source)
    (tmp_path / "input.py").write_text("# coding: base64\nx = 1\n")
    graph = index(tmp_path)
    files = graph.snapshot.files
    assert capture_sources(tmp_path, ["workflow.yml"], files) == {"workflow.yml": source}
    assert any("input.py: input could not be read" in d for d in graph.diagnostics)
    with pytest.raises(ValueError, match="Source encoding"):
        capture_sources(tmp_path, ["input.py"], files)


def test_source_capture_rejects_drift_unmapped_paths_and_oversized_packets(tmp_path):
    original = b"value = 1\n"
    fingerprints = {"app.py": hashlib.sha256(original).hexdigest()}
    (tmp_path / "app.py").write_bytes(b"value = 2\n")
    with pytest.raises(ValueError, match="changed after mapping"):
        capture_sources(tmp_path, ["app.py"], fingerprints)
    with pytest.raises(ValueError, match="analyzed snapshot"):
        capture_sources(tmp_path, ["unmapped.py"], fingerprints)
    oversized = b"#" * 2_000_001
    (tmp_path / "app.py").write_bytes(oversized)
    fingerprints["app.py"] = hashlib.sha256(oversized).hexdigest()
    with pytest.raises(ValueError, match="2000000-byte input limit"):
        capture_sources(tmp_path, ["app.py"], fingerprints)


def test_source_capture_rejects_symlink_ancestors_even_when_fingerprints_match(tmp_path):
    root, outside = tmp_path / "repo", tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    raw = b"value = 1\n"
    (outside / "app.py").write_bytes(raw)
    (root / "alias").symlink_to(outside, target_is_directory=True)
    fingerprints = {"alias/app.py": hashlib.sha256(raw).hexdigest()}

    with pytest.raises(ValueError, match="not a regular repository input"):
        capture_sources(root, ["alias/app.py"], fingerprints)


def test_source_capture_rejects_invalid_python_encoding_instead_of_replacing_bytes(tmp_path):
    raw = b"value = '\xff'\n"
    (tmp_path / "app.py").write_bytes(raw)
    with pytest.raises(ValueError, match="Source encoding"):
        capture_sources(tmp_path, ["app.py"], {"app.py": hashlib.sha256(raw).hexdigest()})


@pytest.mark.parametrize("when", ["before_open", "during_read"])
def test_replaced_input_does_not_reach_the_map_or_source_cache(tmp_path, monkeypatch, when):
    root = tmp_path / "project"
    root.mkdir()
    source = root / "app.py"
    source.write_text("amount = 3\n")
    replacement = tmp_path / "replacement"
    replacement.write_text("amount = 4\n")
    cache = discovery.SourceCache()
    original = discovery.os.open
    inspect = discovery.os.fstat

    def opening(name, *args, **kwargs):
        if name == source and when == "before_open":
            replacement.replace(source)
        return original(name, *args, **kwargs)

    def inspected(fd):
        result = inspect(fd)
        if when == "during_read" and replacement.exists() and result.st_ino == source.stat().st_ino:
            replacement.replace(source)
        return result

    monkeypatch.setattr(discovery.os, "open", opening)
    monkeypatch.setattr(discovery.os, "fstat", inspected)
    with pytest.raises(ValueError, match="source changed during capture"):
        discovery.discover(root, (), cache)
    assert not cache.entries
    assert not replacement.exists()


def test_incremental_capture_and_parse_reuse_detect_same_size_mtime_restored_edits(tmp_path):
    import os

    write(tmp_path, "a.py", "def run():\n    return 1\n")
    write(tmp_path, "b.py", "from a import run\nrun()\n")
    session = IndexSession(tmp_path)
    first = session.scan()
    assert session.last_scan["modules_parsed"] == 2
    warm = session.scan()
    assert warm.snapshot.id == first.snapshot.id
    assert warm.nodes == first.nodes and warm.edges == first.edges
    assert session.last_scan["modules_parsed"] == 0
    assert session.last_scan["files_read"] == 0
    assert session.last_scan["modules_resolved"] == 0
    target = tmp_path / "a.py"
    before = target.stat()
    target.write_text(target.read_text().replace("return 1", "return 2"))
    os.utime(target, ns=(before.st_atime_ns, before.st_mtime_ns))
    changed = session.scan()
    assert changed.snapshot.id != first.snapshot.id
    assert session.last_scan["files_read"] == 1
    assert session.last_scan["modules_parsed"] == 1
    assert session.last_scan["modules_resolved"] == 1
    target.write_text("def renamed():\n    return 2\n")
    changed = session.scan()
    assert session.last_scan["modules_parsed"] == 1
    assert session.last_scan["modules_resolved"] == 2
    assert any(
        e.kind == "calls" and e.path == "b.py" and e.resolution == "unresolved"
        for e in changed.edges
    )


def test_source_capture_over100kb_uses_requested_budget_without_truncation(tmp_path):
    raw = b"#" + b"x" * 150_000 + b"\ndef work():\n    return 1\n"
    (tmp_path / "app.py").write_bytes(raw)
    fingerprints = {"app.py": hashlib.sha256(raw).hexdigest()}
    assert capture_sources(tmp_path, ["app.py"], fingerprints)["app.py"].encode() == raw
    with pytest.raises(ValueError, match="100000-byte input limit"):
        capture_sources(tmp_path, ["app.py"], fingerprints, maximum=100_000)


@pytest.fixture
def git_calls(monkeypatch):
    calls = []
    run = discovery._git

    def observe(folder, *args):
        calls.append(args[0])
        return run(folder, *args)

    monkeypatch.setattr(discovery, "_git", observe)
    return calls


def test_one_listing_distinguishes_untracked_files_without_changing_unusual_names(
    tmp_path, git_calls
):
    repository(tmp_path)
    write(tmp_path, "src/ H original.py", "value = 1\n")
    write(tmp_path, ".gitignore", "ignored*\n")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "initial")
    write(tmp_path, "outside.py", "value = 2\n")
    root = tmp_path / "src"
    write(root, "ignored.py", "value = 3\n")
    write(root, "skip/also.py", "value = 4\n")
    session = IndexSession(root, excluded=("skip",))
    initial = session.snapshot()
    assert not initial.dirty and set(initial.files) == {" H original.py"}
    assert git_calls.count("ls-files") == 1 and len(git_calls) <= 3
    git_calls.clear()
    name = "? file\twith\nspaces.py"
    write(root, name, "value = 5\n")
    added = session.snapshot()
    assert added.dirty and set(added.files) == {" H original.py", name}
    assert added.revision == initial.revision
    assert git_calls.count("ls-files") == 1 and "diff" not in git_calls
    (root / name).unlink()
    assert session.snapshot().id == initial.id
    git(tmp_path, "rm", "--quiet", "src/ H original.py")
    removed = session.snapshot()
    assert removed.dirty and not removed.files


def test_a_plain_directory_can_become_a_repository_between_requests(tmp_path, git_calls):
    session = IndexSession(tmp_path)
    write(tmp_path, "app.py", "value = 1\n")
    plain = session.snapshot()
    assert not plain.dirty and plain.revision is None and "app.py" in plain.files
    assert discovery.worktrees(tmp_path) == []
    assert not git_calls
    repository(tmp_path)
    assert not IndexSession(tmp_path, excluded=("app.py",)).snapshot().dirty
    assert session.snapshot().dirty
    git(tmp_path, "add", "app.py")
    staged = session.snapshot()
    assert staged.dirty and staged.revision is None and staged.files == plain.files
    git(tmp_path, "commit", "-qm", "initial")
    clean = session.snapshot()
    assert not clean.dirty and clean.revision and clean.files == plain.files


def test_failed_inventory_listing_keeps_available_revision_and_change_evidence(
    tmp_path, monkeypatch
):
    repository(tmp_path)
    write(tmp_path, "base.py", "value = 1\n")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "initial")
    before = index(tmp_path).snapshot
    run = discovery._git

    def unavailable(folder, *args):
        return None if "--cached" in args else run(folder, *args)

    monkeypatch.setattr(discovery, "_git", unavailable)
    write(tmp_path, "added.py", "v = 2\n")
    graph = index(tmp_path)
    assert graph.snapshot.revision == before.revision
    assert graph.snapshot.dirty and "added.py" in graph.snapshot.files
    assert any("No Git inventory" in message for message in graph.diagnostics)
    (tmp_path / "added.py").unlink()
    write(tmp_path, "base.py", "value = 7\n")
    assert index(tmp_path).snapshot.dirty


def test_head_filename_is_not_a_revision_in_a_new_repository(tmp_path):
    repository(tmp_path)
    write(tmp_path, "HEAD", "not a commit\n")
    write(tmp_path, ".gitignore", "*.local\n")
    write(tmp_path, "ignored.local", "private\n")
    session = IndexSession(tmp_path)
    first = session.snapshot()
    assert first.revision is None and first.dirty
    assert set(first.files) == {"HEAD", ".gitignore"}
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "initial")
    saved = session.snapshot()
    assert (
        saved.revision
        == subprocess.check_output(
            ["git", "-C", str(tmp_path), "rev-parse", "--verify", "HEAD"], text=True
        ).strip()
    )
    assert saved.files == first.files and not saved.dirty


def test_uncertain_repository_marker_still_delegates_to_git(tmp_path, monkeypatch):
    repository(tmp_path)
    write(tmp_path, ".gitignore", "ignored.py\n")
    write(tmp_path, "ignored.py", "value = 1\n")
    lstat = discovery.os.lstat

    def unavailable(path, *args, **kwargs):
        if path == tmp_path / ".git":
            raise PermissionError("Cannot check this entry")
        return lstat(path, *args, **kwargs)

    monkeypatch.setattr(discovery.os, "lstat", unavailable)
    assert set(IndexSession(tmp_path).snapshot().files) == {".gitignore"}


def test_explicit_git_directory_outside_the_tree_still_controls_the_inventory(
    tmp_path, monkeypatch
):
    root = tmp_path / "project"
    root.mkdir()
    separate = tmp_path / "metadata"
    git(root, "init", "-q", "--bare", str(separate))
    write(root, ".gitignore", "ignored\n")
    write(root, "ignored", "private\n")
    write(root, "pkg/component.py", "value = 1\n")
    with monkeypatch.context() as env:
        env.setenv("GIT_DIR", str(separate))
        env.setenv("GIT_WORK_TREE", str(root))
        git(root, "add", ".")
        git(
            root,
            "-c",
            "user.name=test",
            "-c",
            "user.email=test@example.org",
            "commit",
            "-qm",
            "start",
        )
        snapshot = IndexSession(root).snapshot()
        assert snapshot.revision and not snapshot.dirty
        assert set(snapshot.files) == {".gitignore", "pkg/component.py"}
    assert IndexSession(separate).snapshot().revision == snapshot.revision
