"""Read-only facts and guarded writes for docs/steering. See README.md beside this file."""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from collections import defaultdict
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path

KEYS = ["id", "replaces", "written_by", "owner_approved", "review_when"]
HEADINGS = [
    "# Current steer",
    "## Goal",
    "## Why now",
    "## Priorities",
    "## Stop or avoid",
    "## Still in force",
    "## Check in when",
    "## Acknowledgement",
]
MAX_LINES = 70


def git(root: Path, *args: str) -> str:
    env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0"}
    done = subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, text=True, env=env, check=True
    )
    return done.stdout.strip()


def main_checkout(start: Path) -> Path:
    """Every linked worktree resolves to the one checkout that holds the live steer."""
    common = git(start, "rev-parse", "--path-format=absolute", "--git-common-dir")
    return Path(common).resolve().parent


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else "absent"


def header(text: str) -> dict[str, str]:
    lines = text.splitlines()
    if not lines or lines[0] != "---" or "---" not in lines[1:]:
        raise SystemExit("REFUSED: the steer needs a --- header block")
    pairs = [line.partition(":") for line in lines[1 : lines.index("---", 1)]]
    return {key.strip(): value.strip() for key, _, value in pairs}


def problems(draft: str, live: Path, archive: Path) -> list[str]:
    found, head = [], header(draft)
    lines = draft.splitlines()
    if list(head) != KEYS:
        found.append(f"header keys must be exactly {KEYS}")
    new = head.get("id", "")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}-\d{4}", new):
        found.append("id must look like 2026-12-30-0915 (UTC)")
    old = header(live.read_text())["id"] if live.exists() else "null"
    if head.get("replaces") != old:
        found.append(f"replaces must be {old}")
    if old != "null" and new <= old:
        found.append(f"id must be later than {old}")
    if (archive / f"{new}.md").exists():
        found.append("id is already in the archive")
    if head.get("owner_approved") != "pending":
        found.append("a draft must say owner_approved: pending")
    if not head.get("written_by") or not head.get("review_when"):
        found.append("written_by and review_when need values")
    if [line for line in lines if line.startswith("#")] != HEADINGS:
        found.append(f"headings must be exactly, in order: {HEADINGS}")
    if lines[-1].strip() != "## Acknowledgement":
        found.append("the Acknowledgement section must be last and empty")
    if re.search(r"<[A-Za-z][^>]*>|YYYY|[A-Z]+_[A-Z_]+_OR_|\bTODO\b|\bTBD\b", draft):
        found.append("the draft still contains a placeholder")
    if len(lines) > MAX_LINES:
        found.append(f"{len(lines)} lines; keep it under about 60")
    return found


@contextlib.contextmanager
def locked(root: Path) -> Iterator[None]:
    common = Path(git(root, "rev-parse", "--path-format=absolute", "--git-common-dir"))
    with open(common / "steering.lock", "a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)  # released by the kernel if this process dies
        yield


def replace(live: Path, data: bytes) -> None:
    mode = live.stat().st_mode & 0o777 if live.exists() else 0o664
    fd, name = tempfile.mkstemp(dir=live.parent, prefix=".steer-")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(name, mode)
        os.replace(name, live)
    finally:
        Path(name).unlink(missing_ok=True)
    if live.read_bytes() != data:
        raise SystemExit("FAILED: the installed text does not match")


def install(root: Path, draft: Path, expect: str, approved_draft: str, approved_at: str) -> str:
    live = root / "docs/steering/CURRENT.md"
    archive = live.parent / "archive"
    when = datetime.strptime(approved_at, "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)
    if when > datetime.now(timezone.utc) + timedelta(minutes=1):
        raise SystemExit("REFUSED: the approval time is in the future")
    with locked(root):
        data = draft.read_bytes()
        if hashlib.sha256(data).hexdigest() != approved_draft:
            raise SystemExit("REFUSED: the draft changed after approval; show it again")
        if digest(live) != expect:
            raise SystemExit("REFUSED: CURRENT.md changed; reread, redraft and ask again")
        text = data.decode()
        if found := problems(text, live, archive):
            raise SystemExit("REFUSED: " + "; ".join(found))
        if live.exists():
            before = live.read_bytes()
            archive.mkdir(exist_ok=True)
            kept = archive / f"{header(before.decode())['id']}.md"
            try:
                with open(kept, "xb") as handle:
                    handle.write(before)
                kept.chmod(0o444)
            except FileExistsError:
                pass  # an earlier attempt may have archived these same bytes
            if kept.read_bytes() != before:
                raise SystemExit(f"REFUSED: {kept.name} is already archived with other text")
        stamp = f"owner_approved: yes, {approved_at} UTC"
        replace(live, text.replace("owner_approved: pending", stamp, 1).encode())
    return header(text)["id"]


def acknowledge(root: Path, steer: str, agent: str, note: str) -> str:
    live = root / "docs/steering/CURRENT.md"
    if any(mark in agent + note for mark in "\r\n") or "|" in agent or not agent or not note:
        raise SystemExit("REFUSED: agent and note must each be one non-empty line, no | in agent")
    with locked(root):
        if not live.exists():
            raise SystemExit("REFUSED: there is no live steer")
        text = live.read_text()
        current = header(text)["id"]
        if steer != current:
            raise SystemExit(f"REFUSED: the live steer is {current}; read it first")
        top, mark, entries = text.partition("## Acknowledgement\n")
        if not mark:
            raise SystemExit("REFUSED: no Acknowledgement section")
        now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        line = f"- {agent} | {now} | {steer} | {note}"
        rest = [e for e in entries.splitlines() if e and not e.startswith(f"- {agent} |")]
        replace(live, (top + mark + "\n".join([*rest, line]) + "\n").encode())
    return line


def areas(root: Path, *span: str) -> str:
    total: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for row in git(root, "log", "--no-renames", "--numstat", "--format=", *span).splitlines():
        added, removed, path = row.split("\t")
        if added != "-":
            area = path.split("/")[0] if "/" in path else "root files"
            total[area][0] += int(added)
            total[area][1] += int(removed)
    ranked = sorted(total.items(), key=lambda item: -item[1][0])
    return ", ".join(f"{name} +{up}/-{down}" for name, (up, down) in ranked) or "none"


def ci_runs(root: Path, since: datetime) -> str:
    fields = "status,conclusion,createdAt,startedAt,updatedAt,headSha"
    try:
        done = subprocess.run(
            ["gh", "run", "list", "--workflow", "CI", "-L", "200", "--json", fields],
            cwd=root, capture_output=True, text=True, timeout=40, check=True,
        )  # fmt: skip
        runs = json.loads(done.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        return f"unavailable ({type(error).__name__})"

    def at(value: str) -> datetime:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))

    recent = [run for run in runs if at(run["createdAt"]) >= since]
    ended = [run for run in recent if run["status"] == "completed"]
    good = sorted(
        (at(run["updatedAt"]) - at(run["startedAt"])).total_seconds()
        for run in ended
        if run["conclusion"] == "success"
    )
    middle = f"{good[len(good) // 2]:.0f}s" if good else "n/a"
    latest = "none"
    if runs:
        latest = f"{runs[0]['headSha'][:7]} {runs[0]['conclusion'] or runs[0]['status']}"
    return (
        f"{len(ended)} finished, {len(good)} passed, middle passing run {middle}, "
        f"{len(recent) - len(ended)} unfinished; latest {latest}"
    )


def codex_sessions(root: Path, since: datetime) -> list[str]:
    rows = []
    for path in Path.home().glob(".codex/sessions/*/*/*/*.jsonl"):
        changed = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
        if changed < since:
            continue
        with open(path, "rb") as handle:
            first = json.loads(handle.readline())
            handle.seek(max(0, path.stat().st_size - 3_000_000))
            tail = handle.read().splitlines()[1:]
        folder = (first.get("payload") or {}).get("cwd", "")
        last = ""
        for raw in tail:
            if b'"turn_context"' not in raw and b'"assistant"' not in raw:
                continue
            with contextlib.suppress(ValueError):
                body = json.loads(raw).get("payload") or {}
                folder = body.get("cwd", folder)
                if body.get("role") == "assistant":
                    parts = body.get("content") or []
                    last = " ".join(part.get("text", "") for part in parts) or last
        with contextlib.suppress(OSError, subprocess.CalledProcessError):
            if main_checkout(Path(folder)) == root:
                rows.append(f"{path.stem[-36:]} last wrote {changed:%Y-%m-%d %H:%M} UTC: "
                            f"{' '.join(last.split())[:400]}")  # fmt: skip
    return rows


def facts(root: Path, window: str) -> None:
    match = re.fullmatch(r"(\d+)([hd])", window)
    if not match:
        raise SystemExit("REFUSED: give a window such as 24h or 7d")
    hours = int(match[1]) * (24 if match[2] == "d" else 1)
    now = datetime.now(timezone.utc)
    since = now - timedelta(hours=hours)
    after = f"--since={since.isoformat()}"
    live = root / "docs/steering/CURRENT.md"
    print(f"window: {since:%Y-%m-%d %H:%M} to {now:%Y-%m-%d %H:%M} UTC")
    print("live steer:", header(live.read_text()) if live.exists() else "none (no CURRENT.md)")
    print("head:", git(root, "log", "-1", "--format=%h %cI %s"))
    print("uncommitted:", git(root, "status", "--short").replace("\n", "; ") or "none")
    trees = git(root, "worktree", "list").splitlines()[1:]
    shown = [" ".join(tree.split()) for tree in trees if "/.tmp/" not in tree]
    print(f"linked worktrees: {len(trees)}, {len(trees) - len(shown)} of them scratch;", *shown)
    print("lines in window:", areas(root, after))
    tags = git(root, "tag", "--sort=-creatordate", "--list", "v*").splitlines()
    if tags:
        count = git(root, "rev-list", "--count", f"{tags[0]}..HEAD")
        when = git(root, "log", "-1", "--format=%cs", tags[0])
        print(f"since {tags[0]} ({when}): {count} commits;", areas(root, f"{tags[0]}..HEAD"))
    print("CI in window:", ci_runs(root, since))
    print("Codex sessions in window:", *(codex_sessions(root, since) or ["none"]), sep="\n  ")
    commits = git(root, "log", after, "--format=%h %cd | %s", "--date=format:%d %H:%M")
    print("commits in window:", *(commits.splitlines() or ["none"]), sep="\n  ")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("where", help="print the one live steering folder")
    commands.add_parser("facts", help="read-only status").add_argument(
        "window", nargs="?", default="12h"
    )
    commands.add_parser("check", help="validate a draft").add_argument("draft", type=Path)
    put = commands.add_parser("install", help="install a draft the owner approved")
    put.add_argument("draft", type=Path)
    put.add_argument("--expect-current", required=True)
    put.add_argument("--approved-draft", required=True)
    put.add_argument("--approved-at", required=True, help='"2026-12-30 09:15", UTC')
    ack = commands.add_parser("ack", help="record your own receipt")
    ack.add_argument("id")
    ack.add_argument("--agent", required=True)
    ack.add_argument("--note", required=True)
    args = parser.parse_args()
    root = main_checkout(Path.cwd())
    live = root / "docs/steering/CURRENT.md"
    if args.command == "where":
        print(live.parent)
    elif args.command == "facts":
        facts(root, args.window)
    elif args.command == "check":
        found = problems(args.draft.read_text(), live, live.parent / "archive")
        if found:
            raise SystemExit("REFUSED: " + "; ".join(found))
        print(f"valid\n--expect-current {digest(live)}\n--approved-draft {digest(args.draft)}")
    elif args.command == "install":
        steer = install(
            root, args.draft, args.expect_current, args.approved_draft, args.approved_at
        )
        print(f"written {steer}")
    else:
        print(acknowledge(root, args.id, args.agent, args.note))


if __name__ == "__main__":
    sys.exit(main())
