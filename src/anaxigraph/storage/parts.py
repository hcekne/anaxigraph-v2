"""Graph parts read outside the owning store: another checkout's, and the earlier layout."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Sequence
from hashlib import sha256
from pathlib import Path

from anaxigraph.contracts import FilePart
from anaxigraph.storage.graph_codec import decode_part, decode_sets, encode_part
from anaxigraph.storage.schema import SCHEMA_VERSION


def manifest_digest(manifest: list[tuple[str, str]], diagnostics: Sequence[str]) -> str:
    """Identify the ordered parts and diagnostics, including files no longer on disk."""
    raw = json.dumps([manifest, diagnostics], ensure_ascii=False, separators=(",", ":"))
    return sha256(raw.encode()).hexdigest()


def require_manifest(manifest: list[tuple[str, str]], metadata: dict) -> None:
    # Through schema 7 the digest covered two blobs. Migration joined them into one part.
    if "_edge_count" not in metadata and len(manifest) == 1 and manifest[0][0] == "":
        return
    if manifest_digest(manifest, metadata.get("diagnostics", ())) != metadata.get("_graph_digest"):
        raise ValueError("Saved graph is incomplete: its file list does not match the snapshot")


def read_parts(database: Path, root: Path | None, maximum: int) -> tuple[FilePart, ...] | None:
    """Read another checkout's facts. A copied map needs one unambiguous source root."""
    try:
        db = sqlite3.connect(f"{database.resolve().as_uri()}?mode=ro", uri=True, timeout=2)
        try:
            if db.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
                return None
            db.execute("BEGIN")
            sources = db.execute(
                "SELECT c.root, s.record_id, s.metadata FROM checkouts c "
                "LEFT JOIN snapshots s ON s.root=c.root AND s.id=c.current_id "
                "WHERE c.root=coalesce(?, c.root) LIMIT 2",
                (str(root.resolve()) if root is not None else None,),
            ).fetchall()
            if len(sources) != 1:
                return None
            source, snapshot, metadata = sources[0]
            rows = db.execute(
                "SELECT g.path, g.key, g.data FROM snapshot_parts p "
                "JOIN graph_parts g ON g.root=? AND g.path=p.path AND g.key=p.key "
                "WHERE p.snapshot_key=? ORDER BY p.position",
                (source, snapshot),
            ).fetchall()
        finally:
            db.close()
        require_manifest([(path, key) for path, key, _ in rows], json.loads(metadata))
        return tuple(
            FilePart(path, key, *decode_part(data, maximum=maximum)) for path, key, data in rows
        )
    except (sqlite3.Error, ValueError, OSError, KeyError, TypeError):
        return None


def convert_sets(db: sqlite3.Connection, maximum: int) -> None:
    """Carry graphs saved as whole node and edge sets (schema 7 and earlier) into one part each."""
    db.execute("BEGIN IMMEDIATE")
    rows = db.execute(
        "SELECT s.record_id, n.root, n.data, e.data FROM node_sets n JOIN edge_sets e "
        "ON e.root=n.root AND e.snapshot_id=n.snapshot_id JOIN snapshots s "
        "ON s.root=n.root AND s.id=n.snapshot_id"
    ).fetchall()
    for record_id, root, node_set, edge_set in rows:
        blob = encode_part(*decode_sets(node_set, edge_set, maximum=maximum), "")
        key = sha256(blob).hexdigest()[:32]
        db.execute(
            "INSERT OR IGNORE INTO graph_parts VALUES (?,?,?,?,?)", (root, "", key, len(blob), blob)
        )
        db.execute("INSERT OR REPLACE INTO snapshot_parts VALUES (?,0,'',?)", (record_id, key))
    db.execute("DROP TABLE node_sets")
    db.execute("DROP TABLE edge_sets")
    db.commit()
