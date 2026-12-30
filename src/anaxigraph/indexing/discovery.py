"""Read repository inputs without importing or executing the analyzed project."""

from __future__ import annotations

import fnmatch
import hashlib
import io
import json
import os
import stat
import subprocess
import sys
import tokenize
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from anaxigraph.contracts import Snapshot
from anaxigraph.indexing.facts import SCRIPT_SUFFIXES

EXCLUDED_DIRS = {
    ".git",
    ".venv",
    ".anaxigraph",
    ".anaxigraph-v2",
    ".pytest_cache",
    ".ruff_cache",
    "__pycache__",
    "node_modules",
    "dist",
    "build",
    "htmlcov",
    "test-results",
    "playwright-report",
}
EXCLUDED_SUFFIXES = {".pyc", ".pyo", ".db", ".db-shm", ".db-wal"}
MAX_INPUT_BYTES = 2_000_000
MAX_SOURCE_PACKET_BYTES = MAX_INPUT_BYTES
# Both accepted syntax and AST fingerprints can differ across Python parsers.
INDEX_VERSION = (
    f"facts-v11-{sys.implementation.name}-{sys.version_info.major}.{sys.version_info.minor}"
)


@dataclass
class SourceCache:
    """Bounded process-local captures, never trusted from another checkout.

    Every request still enumerates eligible paths and checks regular-file metadata
    including ctime and inode. Only byte reading, decoding and hashing are reused.
    Moving a symlink into an ancestor cannot hit a cached regular-file entry.
    """

    maximum_bytes: int = 32_000_000
    entries: dict[str, tuple[tuple[int, ...], str, str | None, tuple[str, ...]]] = field(
        default_factory=dict
    )
    bytes_read: int = 0
    files_read: int = 0
    files_reused: int = 0

    def begin(self) -> None:
        self.bytes_read = self.files_read = self.files_reused = 0


def _plain_folder(root: Path, folder: str, known: dict[str, bool]) -> bool:
    """Whether every component of a folder is a real directory; decided once per scan."""
    if not folder:
        return True
    found = known.get(folder)
    if found is None:
        parent, _, name = folder.rpartition("/")
        try:
            found = (
                name != ".."
                and _plain_folder(root, parent, known)
                and stat.S_ISDIR(os.lstat(root / folder).st_mode)
            )
        except OSError:
            found = False
        known[folder] = found
    return found


def _signature(root: Path, relative: str, folders: dict[str, bool]) -> tuple[int, ...] | None:
    """Identity of a regular file reached through no symlink at any component, else None."""
    folder, _, _name = relative.rpartition("/")
    if relative.startswith("/") or not _plain_folder(root, folder, folders):
        return None
    try:
        found = os.lstat(root / relative)
    except OSError:
        return None
    if not stat.S_ISREG(found.st_mode):
        return None
    return _identity(found)


def _identity(found: os.stat_result) -> tuple[int, ...]:
    return found.st_dev, found.st_ino, found.st_size, found.st_mtime_ns, found.st_ctime_ns


def _git(root: Path, *args: str) -> bytes | None:
    try:
        result = subprocess.run(
            ["git", "-C", str(root), *args], capture_output=True, timeout=20, check=False
        )
        return result.stdout if result.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def _possible_repository(root: Path) -> bool:
    """Skip Git only when no checkout, linked worktree or bare repository can be found."""
    if "GIT_DIR" in os.environ or "GIT_WORK_TREE" in os.environ:
        return True
    for folder in (root, *root.parents):
        for name in (".git", "HEAD"):
            try:
                os.lstat(folder / name)
            except FileNotFoundError:
                continue
            except OSError:
                return True  # Let Git decide when the filesystem cannot tell us.
            return True
    return False


def worktrees(root: Path) -> list[Path]:
    """Every checkout of this repository that Git knows, the main one included."""
    if not _possible_repository(root.resolve()):
        return []
    listing = _git(root, "worktree", "list", "--porcelain") or b""
    return [
        Path(os.fsdecode(line[len(b"worktree ") :]))
        for line in listing.splitlines()
        if line.startswith(b"worktree ")
    ]


def _portable_file(parts: tuple[str, ...]) -> bool:
    return parts in {("anaxigraph", "record.json"), ("anaxigraph", "config.json")} or (
        len(parts) == 2
        and parts[0] == "anaxigraph"
        and parts[1].startswith(".record-")
        and parts[1].endswith(".tmp")
    )


def _excluded(path: str, patterns: tuple[str, ...]) -> bool:
    parts = Path(path).parts
    if not parts or _portable_file(parts):
        return True
    if any(part in EXCLUDED_DIRS or part.endswith(".egg-info") for part in parts):
        return True
    if any(path.endswith(suffix) for suffix in EXCLUDED_SUFFIXES):
        return True
    return any(
        fnmatch.fnmatchcase(path, pattern.rstrip("/"))
        or path.startswith(pattern.rstrip("/") + "/")
        or (
            "/" not in pattern.rstrip("/")
            and any(fnmatch.fnmatchcase(part, pattern.rstrip("/")) for part in parts)
        )
        for pattern in patterns
    )


def _paths(listing: bytes | None) -> list[str]:
    return [os.fsdecode(path) for path in (listing or b"").split(b"\0") if path]


def _legacy_record_patterns(root: Path) -> tuple[str, ...]:
    """Recognize old generated partitions without hiding a same-named package.

    Legacy marker files are tiny. Large current records do not need decoding:
    their one reserved JSON path is already excluded above. Python/JS source
    under these directories remains eligible even alongside legacy metadata.
    """
    try:
        raw = _read_input(root, "anaxigraph/record.json", [], 4096)
        if not raw:
            return ()
        value = json.loads(raw)
    except (OSError, ValueError, UnicodeError):
        return ()
    if not isinstance(value, dict) or value.get("format") not in {
        "anaxigraph-record-v2",
        "anaxigraph-record-v3",
        "anaxigraph-record-v4",
    }:
        return ()
    generated = tuple(
        f"anaxigraph/{directory}/*{suffix}"
        for directory in ("mapping", "analyses", "views")
        for suffix in (".json", ".jsonl", ".gz", ".xz", ".md", ".html", ".svg", ".txt")
    )
    return ("anaxigraph/manifest.json", *generated)


def _walk_files(root: Path, excluded: tuple[str, ...]) -> list[str]:
    candidates: list[str] = []
    for directory, dirs, files in os.walk(root, followlinks=False):
        relative = Path(directory).relative_to(root)
        dirs[:] = [name for name in dirs if not _excluded((relative / name).as_posix(), excluded)]
        candidates.extend((relative / name).as_posix() for name in files)
    return sorted(candidates)


def _inventory(
    root: Path, excluded: tuple[str, ...], diagnostics: list[str]
) -> tuple[list[str], str | None, bool]:
    """Choose Git-tracked/untracked inputs and report dirty state in the same scope."""
    listing = revision = None
    if _possible_repository(root):
        listing = _git(
            root, "ls-files", "-t", "--cached", "--others", "--exclude-standard", "-z", "--", "."
        )
        revision = _git(root, "rev-parse", "--verify", "HEAD")
    if listing is None:
        diagnostics.append(
            "No Git inventory available; scanning regular files with default exclusions."
        )
        candidates = _walk_files(root, excluded)
        if revision is None:
            return candidates, None, False
        untracked = _paths(
            _git(root, "ls-files", "--others", "--exclude-standard", "-z", "--", ".")
        )
    else:
        # Each NUL-delimited name has a one-character tag and a space, even in subfolders.
        entries = _paths(listing)
        candidates = sorted({entry[2:] for entry in entries})
        untracked = [entry[2:] for entry in entries if entry.startswith("? ")]
    if revision is None:
        return candidates, None, any(not _excluded(path, excluded) for path in candidates)
    dirty = any(not _excluded(path, excluded) for path in untracked)
    if not dirty:
        changed = _git(root, "diff", "--name-only", "--relative", "-z", "HEAD", "--", ".")
        dirty = any(not _excluded(path, excluded) for path in _paths(changed))
    return candidates, revision.decode().strip(), dirty


def _read_input(
    root: Path,
    relative: str,
    diagnostics: list[str],
    maximum: int = MAX_INPUT_BYTES,
    *,
    signature: tuple[int, ...] | None = None,
) -> bytes | None:
    """Capture one bounded regular input; do not silently truncate parser source."""
    expected = signature or _signature(root, relative, {})
    if expected is None:
        if (root / relative).exists():
            diagnostics.append(f"{relative}: not a regular repository input; not analyzed.")
        return None
    try:
        if expected[2] > maximum:
            diagnostics.append(f"{relative}: exceeds {maximum}-byte input limit; not analyzed.")
            return None
        # Keep the full name in Python's open event for the reads recorder. Recheck
        # each parent and the actual opened file before reading any bytes.
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY
        with os.fdopen(os.open(root / relative, flags), "rb") as stream:
            if (
                _identity(os.fstat(stream.fileno())) != expected
                or _signature(root, relative, {}) != expected
            ):
                raise ValueError(f"{relative}: source changed during capture; rescan.")
            content = stream.read(maximum + 1)
        if len(content) > maximum:
            raise ValueError(f"{relative}: file grew beyond input limit during capture; rescan.")
        if signature is None and _signature(root, relative, {}) != expected:
            raise ValueError(f"{relative}: source changed during capture; rescan.")
        return content
    except OSError as exc:
        diagnostics.append(f"{relative}: input could not be read ({type(exc).__name__}).")
        return None


def _source_text(relative: str, raw: bytes) -> str:
    encoding = "utf-8"
    if relative.endswith((".py", ".pyi")):
        encoding, _ = tokenize.detect_encoding(io.BytesIO(raw).readline)
    return raw.decode(encoding)


def capture_sources(
    root: Path,
    paths: list[str],
    fingerprints: dict[str, str],
    *,
    maximum: int = MAX_SOURCE_PACKET_BYTES,
) -> dict[str, str]:
    """Read exact mapped source for agent packets without following symlinks or executing code.

    The request builder applies its configurable aggregate packet budget. Decode Python
    coding cookies from the same bounded bytes whose fingerprint was checked; never replace an
    invalid sequence silently or return partial source.
    """
    root = root.resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Repository root must be a directory")
    if type(maximum) is not int or not 1 <= maximum <= MAX_INPUT_BYTES:
        raise ValueError(f"Source input budget must be between 1 and {MAX_INPUT_BYTES} bytes")
    sources = {}
    for relative in paths:
        if relative not in fingerprints:
            raise ValueError("Source path must belong to the analyzed snapshot")
        diagnostics: list[str] = []
        raw = _read_input(root, relative, diagnostics, maximum)
        if raw is None:
            raise ValueError(f"Source could not be captured: {relative}; {diagnostics}")
        if hashlib.sha256(raw).hexdigest() != fingerprints[relative]:
            raise ValueError("Source changed after mapping; scan again before annotation")
        try:
            sources[relative] = _source_text(relative, raw)
        except (UnicodeError, SyntaxError, LookupError) as exc:
            raise ValueError(f"Source encoding could not be decoded: {relative}") from exc
    return sources


def _capture_inputs(
    root: Path,
    candidates: list[str],
    excluded: tuple[str, ...],
    diagnostics: list[str],
    cache: SourceCache | None = None,
) -> tuple[dict[str, str], dict[str, str]]:
    """Fingerprint captured bytes and decode supported Python inputs from those exact bytes.

    A binary file is fingerprinted like any other input, so that a change to it is seen, and
    never read as text.
    """
    files: dict[str, str] = {}
    contents: dict[str, str] = {}
    next_entries = {}
    cache_bytes = 0
    folders: dict[str, bool] = {}
    if cache is not None:
        cache.begin()
    for relative in candidates:
        if _excluded(relative, excluded):
            continue
        signature = _signature(root, relative, folders) if cache is not None else None
        saved = cache.entries.get(relative) if cache is not None else None
        if saved is not None and signature == saved[0]:
            assert cache is not None  # A saved entry can only come from this cache.
            _, fingerprint, source, errors = saved
            files[relative] = fingerprint
            if source is not None:
                contents[relative] = source
            diagnostics.extend(errors)
            next_entries[relative] = saved
            cache_bytes += len(source.encode()) if source is not None else 0
            cache.files_reused += 1
            continue
        before_errors = len(diagnostics)
        content = _read_input(root, relative, diagnostics, signature=signature)
        if content is None:
            continue
        if cache is not None:
            cache.bytes_read += len(content)
            cache.files_read += 1
        suffix = Path(relative).suffix
        files[relative] = hashlib.sha256(content).hexdigest()
        try:
            if suffix in {".py", ".pyi"} or (
                suffix in SCRIPT_SUFFIXES and b"\0" not in content[:8192]
            ):
                contents[relative] = _source_text(relative, content)
        except (UnicodeError, SyntaxError, LookupError) as exc:
            diagnostics.append(f"{relative}: input could not be read ({type(exc).__name__}).")
        if cache is not None and signature is not None:
            if _signature(root, relative, {}) != signature:
                raise ValueError(f"{relative}: source changed during capture; rescan.")
            source = contents.get(relative)
            size = len(source.encode()) if source is not None else 0
            if cache_bytes + size <= cache.maximum_bytes:
                next_entries[relative] = (
                    signature,
                    files[relative],
                    source,
                    tuple(diagnostics[before_errors:]),
                )
                cache_bytes += size
    if cache is not None:
        # New entries can precede reused entries in sorted inventory order. Bound
        # the final set too, rather than letting those later cache hits exceed it.
        retained, used = {}, 0
        for relative, entry in next_entries.items():
            size = len(entry[2].encode()) if entry[2] is not None else 0
            if used + size <= cache.maximum_bytes:
                retained[relative] = entry
                used += size
        cache.entries = retained
    return files, contents


def discover(
    root: Path, excluded: tuple[str, ...], cache: SourceCache | None = None
) -> tuple[Snapshot, dict[str, str], list[str]]:
    root = root.resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Repository root must be a directory")
    diagnostics: list[str] = []
    configured_exclusions = excluded
    excluded = tuple(sorted(set(excluded) | set(_legacy_record_patterns(root))))
    candidates, revision, dirty = _inventory(root, excluded, diagnostics)
    files, contents = _capture_inputs(root, candidates, excluded, diagnostics, cache)
    identity = {
        "root": str(root),
        "revision": revision,
        "dirty": dirty,
        "files": files,
        "excluded": sorted(configured_exclusions),
        "indexer": INDEX_VERSION,
    }
    snapshot_id = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    return (
        Snapshot(
            id=snapshot_id,
            root=str(root),
            revision=revision,
            dirty=dirty,
            files=files,
            created_at=datetime.now(timezone.utc).isoformat(),
        ),
        contents,
        diagnostics,
    )
