"""Knowledge lifecycle tests, including bounded writes and failed publication."""

from __future__ import annotations

import sqlite3
import zlib
from base64 import b64encode
from dataclasses import replace
from pathlib import Path
from random import Random

import pytest

from anaxigraph.analysis.retrieval import rank_owners
from anaxigraph.contracts import Edge, Graph, Node, Snapshot
from anaxigraph.storage import Store
from anaxigraph.storage.schema import SCHEMA_VERSION


def graph(root: Path, identity: str = "one", fingerprint: str = "source-a") -> Graph:
    return Graph(
        Snapshot(
            identity,
            str(root.resolve()),
            "base",
            True,
            {"a.py": fingerprint, "b.py": "source-b"},
            "2026-10-25T00:00:00Z",
        ),
        (
            Node("module:a.py", "module", "accounting", "a.py", data={"loc": 12}),
            Node("module:b.py", "module", "storage", "b.py", data={"loc": 4}),
            Node("symbol:a.py:run", "function", "run", "a.py", 3),
        ),
        (Edge("module:a.py", "module:b.py", "imports", "a.py"),),
        ("Dynamic import remains unresolved",),
    )


def annotated(graph: Graph, node_id: str = "module:a.py") -> Node:
    return next(node for node in graph.nodes if node.id == node_id)


def test_round_trip_and_empty_checkout(tmp_path: Path) -> None:
    store = Store(tmp_path / "knowledge.sqlite")
    original = graph(tmp_path / "checkout")
    assert store.load_graph(original.snapshot.root) is None
    store.save_graph(original)
    assert store.load_graph(original.snapshot.root) == original
    stats = store.stats(original.snapshot.root)
    assert stats["nodes"] == 3
    assert stats["edges"] == 1
    assert stats["modules"] == 2
    assert stats["annotations"] == 0
    assert stats["bytes"] <= stats["max_bytes"]


def test_damaged_compressed_part_is_a_readable_error_without_changing_storage(tmp_path):
    store = Store(tmp_path / "knowledge.sqlite")
    store.save_graph(graph(tmp_path))
    with sqlite3.connect(store.path) as db:
        db.execute("UPDATE graph_parts SET data=?", (b"damaged",))
    before = store.path.read_bytes()
    with pytest.raises(ValueError, match="graph part"):
        Store(store.path).load_graph(str(tmp_path))
    assert store.path.read_bytes() == before


def test_unchanged_cycles_do_not_write_or_grow_storage(tmp_path: Path) -> None:
    store = Store(tmp_path / "knowledge.sqlite")
    current = graph(tmp_path)
    store.save_graph(current)
    body = {
        "overview": "Coordinates invoice creation.",
        "detail": "Keeps currency rules local.",
        "provenance": {"provider": "fixture", "model": "fixture"},
    }
    store.annotate(current.snapshot.root, "one", "module:a.py", body)
    store.save_review(current.snapshot.root, "one", "review-1", "patterns", {"findings": []})
    before = store.path.read_bytes()
    for _ in range(30):
        store.save_graph(replace(current, snapshot=replace(current.snapshot, created_at="later")))
        store.annotate(current.snapshot.root, "one", "module:a.py", body)
        store.save_review(current.snapshot.root, "one", "review-1", "patterns", {"findings": []})
    assert store.path.read_bytes() == before
    assert store.stats(current.snapshot.root)["snapshots"] == 1
    assert store.stats(current.snapshot.root)["reviews"] == 1


def test_new_snapshot_reuses_only_matching_annotations(tmp_path: Path) -> None:
    store = Store(tmp_path / "knowledge.sqlite")
    first = graph(tmp_path)
    store.save_graph(first)
    body = {"overview": "Owns invoice rules.", "context_fingerprint": "context-one"}
    store.annotate(first.snapshot.root, "one", "module:a.py", body)
    second = replace(
        graph(tmp_path, "two"),
        snapshot=replace(
            graph(tmp_path, "two").snapshot, files={"a.py": "source-a", "b.py": "changed-b"}
        ),
    )
    store.save_graph(second)
    loaded = store.load_graph(first.snapshot.root)
    assert loaded is not None
    node = annotated(loaded)
    assert node.data["annotation"] == body
    assert node.data["annotation_status"] == "current"
    # Application-level dependency context is preserved, not silently rewritten.
    assert node.data["annotation"]["context_fingerprint"] == "context-one"


def test_changed_source_keeps_explicit_stale_annotation_and_old_baseline(tmp_path: Path) -> None:
    store = Store(tmp_path / "knowledge.sqlite")
    store.save_graph(graph(tmp_path))
    store.annotate(str(tmp_path), "one", "module:a.py", {"overview": "Old responsibility."})
    store.save_graph(graph(tmp_path, "two", "changed-a"))
    current = store.load_graph(str(tmp_path))
    previous = store.load_graph(str(tmp_path), "one")
    assert current is not None and previous is not None
    assert annotated(current).data["annotation_status"] == "stale"
    assert annotated(previous).data["annotation_status"] == "current"
    assert store.stats(str(tmp_path))["stale_annotations"] == 1
    store.annotate(str(tmp_path), "two", "module:a.py", {"overview": "New responsibility."})
    refreshed = store.load_graph(str(tmp_path))
    assert refreshed is not None
    assert annotated(refreshed).data["annotation_status"] == "current"
    assert annotated(previous).data["annotation"]["overview"] == "Old responsibility."


def test_stale_submissions_and_fingerprint_mismatch_are_rejected(tmp_path: Path) -> None:
    store = Store(tmp_path / "knowledge.sqlite")
    store.save_graph(graph(tmp_path))
    store.save_graph(graph(tmp_path, "two", "changed"))
    with pytest.raises(ValueError, match="stale"):
        store.annotate(str(tmp_path), "one", "module:a.py", {"overview": "Too late."})
    with pytest.raises(ValueError, match="fingerprint"):
        store.annotate(str(tmp_path), "two", "module:a.py", {"fingerprint": "wrong"})
    with pytest.raises(ValueError, match="fingerprint"):
        store.annotate(str(tmp_path), "two", "unknown", {"overview": "Missing target."})
    with pytest.raises(ValueError, match="stale"):
        store.save_review(str(tmp_path), "one", "late", "patterns", {})


def test_snapshot_identity_cannot_change_meaning(tmp_path: Path) -> None:
    store = Store(tmp_path / "knowledge.sqlite")
    original = graph(tmp_path)
    store.save_graph(original)
    with pytest.raises(ValueError, match="identity"):
        store.save_graph(graph(tmp_path, fingerprint="different"))
    assert store.load_graph(str(tmp_path)) == original


def test_only_current_and_previous_snapshots_survive(tmp_path: Path) -> None:
    store = Store(tmp_path / "knowledge.sqlite")
    for number in range(10):
        store.save_graph(graph(tmp_path, str(number), f"source-{number}"))
    assert store.load_graph(str(tmp_path), "7") is None
    assert store.load_graph(str(tmp_path), "8") is not None
    assert store.load_graph(str(tmp_path), "9") is not None
    assert store.stats(str(tmp_path))["snapshots"] == 2
    assert store.stats(str(tmp_path))["snapshot_id"] == "9"
    assert store.stats(str(tmp_path))["previous_snapshot_id"] == "8"


def test_checkout_isolation_preserves_distinct_searchable_annotations(tmp_path: Path) -> None:
    store = Store(tmp_path / "knowledge.sqlite")
    for name in ("left", "right"):
        current = graph(tmp_path / name)
        store.save_graph(current)
        store.annotate(
            current.snapshot.root, "one", "module:a.py", {"overview": f"{name} invoices"}
        )
    left = store.load_graph(str(tmp_path / "left"))
    right = store.load_graph(str(tmp_path / "right"))
    assert left is not None and right is not None
    assert annotated(left).data["annotation"]["overview"] == "left invoices"
    assert annotated(right).data["annotation"]["overview"] == "right invoices"
    assert len(rank_owners(left, {}, "invoices", 1)) == 1
    assert rank_owners(left, {}, "right") == []
    assert rank_owners(left, {}, '" OR *') == []
    assert rank_owners(left, {}, "") == []


def test_requests_survive_completed_review_retention(tmp_path: Path) -> None:
    store = Store(tmp_path / "knowledge.sqlite", request_limit=64)
    store.save_graph(graph(tmp_path))
    for number in range(70):
        store.save_review(str(tmp_path), "one", str(number), "request", {"packet": number})
    for number in range(25):
        store.save_review(str(tmp_path), "one", str(number), "patterns", {"findings": []})
    assert len(store.reviews(str(tmp_path), "request")) == 70
    assert len(store.reviews(str(tmp_path), "patterns")) == 25
    assert store.stats(str(tmp_path))["reviews"] == 95
    assert store.reviews(str(tmp_path), "patterns")[0]["id"] == "24"
    store.save_graph(graph(tmp_path, "two"))
    assert store.reviews(str(tmp_path), "request")[0]["status"] == "stale"
    store.save_review(str(tmp_path), "two", "current", "request", {"packet": "current"})
    assert len(store.reviews(str(tmp_path), "request")) == 65


def test_oversized_records_preserve_valid_state(tmp_path: Path) -> None:
    store = Store(tmp_path / "knowledge.sqlite")
    original = graph(tmp_path)
    store.save_graph(original)
    before = store.path.read_bytes()
    with pytest.raises(ValueError, match="limit"):
        store.annotate(str(tmp_path), "one", "module:a.py", {"overview": "x" * 70_000})
    with pytest.raises(ValueError, match="limit"):
        Store(store.path, max_record_bytes=262_144).save_review(
            str(tmp_path), "one", "large", "request", {"packet": "x" * 300_000}
        )
    assert store.path.read_bytes() == before


def test_sqlite_capacity_failure_rolls_back_map_and_cleans_journal(tmp_path: Path) -> None:
    store = Store(tmp_path / "knowledge.sqlite", max_bytes=131_072)
    original = graph(tmp_path)
    store.save_graph(original)
    large = graph(tmp_path, "too-large")
    large = replace(
        large,
        nodes=tuple(
            Node(
                f"module:{number}.py",
                "module",
                str(number),
                f"{number}.py",
                data={"note": b64encode(Random(number).randbytes(4500)).decode()},
            )
            for number in range(30)
        ),
    )
    with pytest.raises(ValueError, match="budget"):
        store.save_graph(large)
    assert store.load_graph(str(tmp_path)) == original
    assert not Path(str(store.path) + "-journal").exists()
    assert store.path.stat().st_size <= store.max_bytes


def test_annotations_are_canonical_not_copied_into_node_rows(tmp_path: Path) -> None:
    store = Store(tmp_path / "knowledge.sqlite")
    store.save_graph(graph(tmp_path))
    store.annotate(
        str(tmp_path), "one", "module:a.py", {"overview": "Purpose.", "detail": "Unique narrative."}
    )
    store.save_graph(graph(tmp_path, "two"))
    with sqlite3.connect(store.path) as db:
        assert db.execute("SELECT count(*) FROM annotations").fetchone()[0] == 1
        assert all(
            "Unique narrative" not in zlib.decompress(row[0]).decode()
            for row in db.execute("SELECT data FROM graph_parts")
        )
        assert not db.execute("SELECT 1 FROM sqlite_master WHERE name='search'").fetchone()


def test_changed_large_map_keeps_two_complete_snapshots_compact(tmp_path: Path) -> None:
    """Long symbol identities must not be repeated for every stored edge."""
    paths = [
        "src/responsibility_boundaries/" + "tenant_invoice_domain_" * 3 + f"feature_{n}/service.py"
        for n in range(300)
    ]
    symbols = [f"symbol:{path}#InvoiceCoordinationService.create_and_validate" for path in paths]
    nodes = tuple(
        node
        for path, symbol in zip(paths, symbols)
        for node in (
            Node(f"module:{path}", "module", "InvoiceCoordinationService", path, data={"loc": 100}),
            Node(symbol, "function", "create_and_validate", path, 10),
        )
    )
    edges = tuple(
        Edge(
            symbols[n % 300],
            symbols[(n * 17 + n // 300 + 1) % 300],
            "calls",
            paths[n % 300],
            n % 100 + 1,
            "resolved" if n % 3 else "ambiguous",
        )
        for n in range(12_000)
    )
    snapshot = Snapshot(
        "a" * 64,
        str(tmp_path),
        "base",
        False,
        {path: "f" * 64 for path in paths},
        "2026-10-25T00:00:00Z",
    )
    first = Graph(snapshot, nodes, edges)
    second = replace(
        first, snapshot=replace(snapshot, id="b" * 64, files=snapshot.files | {paths[0]: "changed"})
    )
    store = Store(tmp_path / "knowledge.sqlite")
    store.save_graph(first)
    store.save_graph(second)
    current = store.load_graph(str(tmp_path))
    previous = store.load_graph(str(tmp_path), first.snapshot.id)
    assert current is not None and previous is not None
    assert current.edges == previous.edges == edges
    assert current.snapshot.files[paths[0]] == "changed"
    assert previous.snapshot.files[paths[0]] == "f" * 64
    assert store.stats(str(tmp_path))["snapshots"] == 2
    assert store.stats(str(tmp_path))["edges"] == 12_000
    assert store.path.stat().st_size < 5_000_000
    before = store.path.read_bytes()
    store.save_graph(second)
    assert store.path.read_bytes() == before


def test_knowledge_token_is_read_stable_and_changes_for_other_store_writes(tmp_path: Path) -> None:
    store = Store(tmp_path / "knowledge.sqlite")
    store.save_graph(graph(tmp_path))
    before = store.knowledge_token(str(tmp_path))
    other = Store(store.path)
    assert other.knowledge_token(str(tmp_path)) == before
    store.load_graph(str(tmp_path))
    store.stats(str(tmp_path))
    store.reviews(str(tmp_path))
    assert store.knowledge_token(str(tmp_path)) == before
    other.annotate(str(tmp_path), "one", "module:a.py", {"overview": "Updated elsewhere."})
    assert store.knowledge_token(str(tmp_path)) != before
    loaded = store.load_graph(str(tmp_path))
    assert loaded is not None
    assert annotated(loaded).data["annotation"]["overview"] == "Updated elsewhere."


def test_graph_materialization_holds_one_consistent_read_transaction(
    tmp_path: Path, monkeypatch
) -> None:
    store = Store(tmp_path / "knowledge.sqlite")
    original = graph(tmp_path)
    store.save_graph(original)
    read_annotations = store._annotation_rows
    blocked = []

    def concurrent_publication(db, root):
        writer = sqlite3.connect(store.path, timeout=0)
        try:
            # A publisher may obtain its reserved lock, but cannot commit/prune
            # underneath an in-progress read of the old snapshot.
            writer.execute(
                "DELETE FROM source_nodes WHERE snapshot_key IN "
                "(SELECT record_id FROM snapshots WHERE root=?)",
                (str(tmp_path),),
            )
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                writer.commit()
            blocked.append(True)
        finally:
            writer.rollback()
            writer.close()
        return read_annotations(db, root)

    monkeypatch.setattr(store, "_annotation_rows", concurrent_publication)
    assert store.load_graph(str(tmp_path)) == original
    assert blocked == [True]


def test_annotations_publish_together_and_retries_do_not_advance_readers(tmp_path, monkeypatch):
    store = Store(tmp_path / "knowledge.sqlite")
    root = str(tmp_path)
    store.save_graph(graph(tmp_path))
    reader = Store(store.path)
    ids = ("module:a.py", "module:b.py")
    batch = {key: {"overview": f"About {key}"} for key in ids}
    version = reader.knowledge_token(root)
    read_rows = store._annotation_rows
    observed = []

    def between_writes(db, checkout, node_id):
        if node_id == ids[1]:
            assert db.execute("SELECT count(*) FROM annotations").fetchone()[0] == 1
            observed.append(reader.stats(root)["annotations"])
        return read_rows(db, checkout, node_id)

    with monkeypatch.context() as local:
        local.setattr(store, "_annotation_rows", between_writes)
        assert store.annotate_batch(root, "one", batch) is True
    assert observed == [0]
    assert reader.stats(root)["annotations"] == 2
    updated = reader.knowledge_token(root)
    assert updated == (version[0], version[1] + 1)
    assert store.annotate_batch(root, "one", batch) is False
    assert reader.knowledge_token(root) == updated
    # Even an identical summary needs publishing for the new source fingerprint.
    store.save_graph(graph(tmp_path, "two", "new"))
    assert annotated(reader.load_graph(root)).data["annotation_status"] == "stale"
    assert store.annotate_batch(root, "two", batch) is True
    assert annotated(reader.load_graph(root)).data["annotation_status"] == "current"


@pytest.mark.parametrize("last", [{"fingerprint": "wrong"}, {"overview": "x" * 70_000}])
def test_invalid_last_annotation_preserves_the_previous_publication(tmp_path, last):
    store = Store(tmp_path / "knowledge.sqlite")
    root = str(tmp_path)
    store.save_graph(graph(tmp_path))
    store.annotate(root, "one", "module:a.py", {"overview": "Original"})
    before = store.knowledge_token(root), store.load_graph(root)
    with pytest.raises(ValueError, match="fingerprint|65,536"):
        store.annotate_batch(
            root, "one", {"module:a.py": {"overview": "Rejected"}, "module:b.py": last}
        )
    reopened = Store(store.path)
    assert (reopened.knowledge_token(root), reopened.load_graph(root)) == before


def test_annotation_updates_only_its_canonical_document(tmp_path, monkeypatch):
    store = Store(tmp_path / "knowledge.sqlite")
    store.save_graph(graph(tmp_path))

    def forbidden(*args):
        pytest.fail("An annotation write must not materialize the entire graph")

    monkeypatch.setattr(store, "_parts", forbidden)
    store.annotate(str(tmp_path), "one", "module:a.py", {"overview": "Invoice export."})
    with sqlite3.connect(store.path) as db:
        assert db.execute("SELECT count(*) FROM annotations").fetchone()[0] == 1
        assert "Invoice export." in db.execute("SELECT body FROM annotations").fetchone()[0]


def test_all_current_batch_reviews_survive_and_only_matching_scope_is_replaced(tmp_path):
    store = Store(tmp_path / "knowledge.sqlite")
    store.save_graph(graph(tmp_path))
    for number in range(150):
        store.save_review(
            str(tmp_path),
            "one",
            str(number),
            "patterns",
            {"scope": [f"module:{number}.py"], "result": {"evaluations": []}},
        )
    assert len(store.reviews(str(tmp_path), "patterns")) == 150
    store.save_review(
        str(tmp_path),
        "one",
        "replacement",
        "patterns",
        {"scope": ["module:42.py"], "result": {"evaluations": [{"rating": None}]}},
    )
    assert len(store.reviews(str(tmp_path), "patterns")) == 150
    assert store.get_review(str(tmp_path), "42", "patterns") is None
    assert store.get_review(str(tmp_path), "replacement", "patterns") is not None
    for number in range(5):
        store.save_graph(graph(tmp_path, f"later-{number}", f"changed-{number}"))
    saved = store.get_review(str(tmp_path), "replacement", "patterns")
    assert saved is not None and saved["status"] == "stale"


def test_v6_migration_removes_derived_index_and_preserves_canonical_knowledge(tmp_path):
    store = Store(tmp_path / "knowledge.sqlite")
    original = graph(tmp_path)
    store.save_graph(original)
    store.pin_baseline(str(tmp_path))
    store.annotate(str(tmp_path), "one", "module:a.py", {"overview": "Invoice export."})
    store.save_review(str(tmp_path), "one", "saved", "patterns", {"findings": []})
    with sqlite3.connect(store.path) as db:
        db.executescript(
            "CREATE VIRTUAL TABLE search USING fts5("
            "name,path,overview,root UNINDEXED,node_id UNINDEXED,status UNINDEXED);"
            "INSERT INTO search VALUES ('accounting','a.py','Invoice export.','root','module:a.py','current');"
            "PRAGMA user_version=6;"
        )
    migrated = Store(store.path)
    current = migrated.load_graph(str(tmp_path))
    assert current is not None and current.snapshot == original.snapshot
    assert annotated(current).data["annotation"]["overview"] == "Invoice export."
    assert migrated.stats(str(tmp_path))["pinned_snapshot_id"] == "one"
    assert migrated.get_review(str(tmp_path), "saved", "patterns")["result"] == {"findings": []}
    with sqlite3.connect(store.path) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        assert not db.execute("SELECT 1 FROM sqlite_master WHERE name LIKE 'search%'").fetchone()
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    backup = store.path.with_name(f"knowledge.sqlite.pre-v{SCHEMA_VERSION}.sqlite")
    with sqlite3.connect(backup) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 6
        assert db.execute("SELECT overview FROM search").fetchone()[0] == "Invoice export."


def test_v3_migration_preserves_saved_analyses_and_removes_snapshot_cascade(tmp_path):
    import json
    from dataclasses import asdict

    path = tmp_path / "knowledge.sqlite"
    # Build an actual version3 store shape rather than a no-op migration path.
    from anaxigraph.storage.schema import SCHEMA

    old = (
        SCHEMA.replace(
            "updated_at INTEGER NOT NULL, scope_key TEXT NOT NULL DEFAULT '',",
            "updated_at INTEGER NOT NULL,",
        )
        .replace(
            "PRIMARY KEY(root, id, kind)\n",
            "PRIMARY KEY(root, id, kind),\n"
            "    FOREIGN KEY(root, snapshot_id) REFERENCES snapshots(root, id) ON DELETE CASCADE\n",
        )
        .replace("CREATE INDEX IF NOT EXISTS review_scope ON reviews(root,kind,scope_key);", "")
    )
    with sqlite3.connect(path) as db:
        db.executescript(old + "\nPRAGMA user_version=3;")
        db.execute(
            "INSERT INTO snapshots(root,id,metadata) VALUES (?,?,?)",
            (str(tmp_path), "one", json.dumps(asdict(graph(tmp_path).snapshot))),
        )
        db.execute(
            "INSERT INTO reviews VALUES (?,?,?,?,?,?,?)",
            (str(tmp_path), "saved", "patterns", "one", '{"findings":[]}', "original", 1),
        )
    store = Store(path)
    assert store.get_review(str(tmp_path), "saved", "patterns")["result"] == {"findings": []}
    backups = list(tmp_path.glob("knowledge.sqlite.pre-v*.sqlite"))
    assert len(backups) == 1
    with sqlite3.connect(backups[0]) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 3
        assert (
            db.execute("SELECT result FROM reviews WHERE id='saved'").fetchone()[0]
            == '{"findings":[]}'
        )
    assert not list(tmp_path.glob("*.tmp"))
    before_backup = backups[0].read_bytes()
    Store(path)
    assert backups[0].read_bytes() == before_backup
    store.save_graph(graph(tmp_path))
    for number in range(4):
        store.save_graph(graph(tmp_path, str(number), f"source-{number}"))
    assert store.get_review(str(tmp_path), "saved", "patterns")["status"] == "stale"


def test_review_compression_retries_without_growth_and_does_not_invalidate_graph_cache(tmp_path):
    store = Store(tmp_path / "knowledge.sqlite")
    store.save_graph(graph(tmp_path))
    token = store.knowledge_token(str(tmp_path))
    graph_bytes = store.path.stat().st_size
    request = {"packet": "catalogue data " * 30_000}
    store.save_review(str(tmp_path), "one", "request", "request", request)
    before = store.path.read_bytes()
    assert store.knowledge_token(str(tmp_path)) == token
    assert store.get_review(str(tmp_path), "request", "request")["result"] == request
    store.save_review(str(tmp_path), "one", "request", "request", request)
    assert store.path.read_bytes() == before
    assert len(before) - graph_bytes < 8192
    store.annotate(str(tmp_path), "one", "module:a.py", {"overview": "New meaning."})
    assert store.knowledge_token(str(tmp_path)) != token


def test_completed_review_query_skips_request_payloads_and_tracks_only_proposals(tmp_path):
    store = Store(tmp_path / "knowledge.sqlite")
    store.save_graph(graph(tmp_path))
    initial = store.review_token(str(tmp_path))
    store.save_review(str(tmp_path), "one", "pending", "request", {"packet": "source"})
    assert store.review_token(str(tmp_path)) == initial
    store.save_review(str(tmp_path), "one", "finished", "patterns", {"findings": []})
    assert store.review_token(str(tmp_path)) != initial
    # A corrupt request is deliberately unreadable: completed-only queries must
    # filter it in SQL, not deserialize every packet and filter afterward.
    with sqlite3.connect(store.path) as db:
        db.execute("UPDATE reviews SET result=? WHERE kind='request'", (b"not-zlib",))
    rows = store.reviews(str(tmp_path), include_requests=False)
    assert len(rows) == 1 and rows[0]["id"] == "finished"
    with pytest.raises(ValueError, match="compressed JSON"):
        store.get_review(str(tmp_path), "pending", "request")


def test_whole_graph_sets_from_schema_seven_become_one_part_and_keep_the_baseline(tmp_path):
    import hashlib
    import json

    store = Store(tmp_path / "knowledge.sqlite")
    original = graph(tmp_path)
    store.save_graph(original)
    store.pin_baseline(str(tmp_path))
    store.annotate(str(tmp_path), "one", "module:a.py", {"overview": "Invoice export."})
    nodes = [
        {"id": n.id, "kind": n.kind, "name": n.name, "path": n.path, "line": n.line, "data": n.data}
        for n in original.nodes
    ]
    edges = {
        "symbols": ["module:a.py", "module:b.py"],
        "paths": ["a.py"],
        "kinds": ["imports"],
        "resolutions": ["resolved"],
        "edges": [[0, 1, 0, 0, 1, 0]],
    }
    with sqlite3.connect(store.path) as db:
        db.executescript(
            "CREATE TABLE node_sets (root TEXT, snapshot_id TEXT, data BLOB);"
            "CREATE TABLE edge_sets (root TEXT, snapshot_id TEXT, data BLOB, edge_count INTEGER);"
            "DELETE FROM snapshot_parts; DELETE FROM graph_parts; PRAGMA user_version=7;"
        )
        node_blob = zlib.compress(json.dumps(nodes).encode())
        edge_blob = zlib.compress(json.dumps(edges).encode())
        metadata = json.loads(db.execute("SELECT metadata FROM snapshots").fetchone()[0])
        metadata.pop("_edge_count")
        metadata["_graph_digest"] = hashlib.sha256(
            node_blob + edge_blob + json.dumps(original.diagnostics).encode()
        ).hexdigest()
        db.execute("UPDATE snapshots SET metadata=?", (json.dumps(metadata),))
        db.execute(
            "INSERT INTO node_sets VALUES (?,?,?)",
            (str(tmp_path), "one", node_blob),
        )
        db.execute(
            "INSERT INTO edge_sets VALUES (?,?,?,1)",
            (str(tmp_path), "one", edge_blob),
        )
    migrated = Store(store.path)
    current = migrated.load_graph(str(tmp_path))
    assert current is not None
    assert current.edges == original.edges and current.snapshot == original.snapshot
    assert annotated(current).data["annotation"]["overview"] == "Invoice export."
    assert migrated.stats(str(tmp_path))["pinned_snapshot_id"] == "one"
    with sqlite3.connect(store.path) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        assert not db.execute("SELECT 1 FROM sqlite_master WHERE name='node_sets'").fetchone()
    assert store.path.with_name(f"knowledge.sqlite.pre-v{SCHEMA_VERSION}.sqlite").exists()


def test_a_change_to_one_file_writes_one_part_and_shares_the_rest(tmp_path):
    from anaxigraph.contracts import FilePart

    store = Store(tmp_path / "knowledge.sqlite")
    first = graph(tmp_path)

    def parts(of: Graph, changed: str = "") -> tuple[FilePart, ...]:
        return tuple(
            FilePart(
                path,
                f"{path}-{changed if path == 'a.py' else ''}",
                tuple(node for node in of.nodes if node.path == path),
                tuple(edge for edge in of.edges if edge.path == path),
                '{"kept":"verbatim"}',
            )
            for path in ("a.py", "b.py")
        )

    ordered = replace(first, nodes=tuple(n for part in parts(first) for n in part.nodes))
    store.save_graph(ordered, parts(ordered))
    second = replace(
        ordered,
        snapshot=replace(ordered.snapshot, id="two", files={"a.py": "new", "b.py": "source-b"}),
    )
    store.save_graph(second, parts(second, "changed"))
    with sqlite3.connect(store.path) as db:
        rows = db.execute("SELECT path, key FROM graph_parts ORDER BY path, key").fetchall()
    assert rows == [("a.py", "a.py-"), ("a.py", "a.py-changed"), ("b.py", "b.py-")]
    assert store.load_graph(str(tmp_path)) == second
    assert store.load_graph(str(tmp_path), "one") == ordered
    saved = store.load_parts(str(tmp_path))
    assert saved is not None and [part.state for part in saved] == ['{"kept":"verbatim"}'] * 2
    store.save_graph(
        replace(second, snapshot=replace(second.snapshot, id="three")), parts(second, "changed")
    )
    store.save_graph(
        replace(second, snapshot=replace(second.snapshot, id="four")), parts(second, "changed")
    )
    with sqlite3.connect(store.path) as db:
        # Parts no kept snapshot refers to are removed with it.
        assert db.execute("SELECT count(*) FROM graph_parts").fetchone()[0] == 2
