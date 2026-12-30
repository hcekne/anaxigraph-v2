"""Checks for steer.py in throwaway repositories. Run explicitly; not part of CI."""

from __future__ import annotations

import hashlib
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

SCRIPT = Path(__file__).with_name("steer.py")
FIRST, SECOND = "2026-01-01-0900", "2026-01-02-0900"


def run(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args], cwd=root, capture_output=True, text=True
    )


def draft(root: Path, steer: str, replaces: str, extra: str = "") -> Path:
    path = root.parent / f"{steer}.md"
    path.write_text(
        f"---\nid: {steer}\nreplaces: {replaces}\nwritten_by: test\nowner_approved: pending\n"
        "review_when: next release\n---\n# Current steer\n## Goal\nShip.\n## Why now\n- A finding.\n"
        f"## Priorities\n1. Try it.{extra}\n## Stop or avoid\n- Nothing.\n## Still in force\n- None.\n"
        "## Check in when\n- Done.\n## Acknowledgement\n"
    )
    return path


def approve(root: Path, path: Path) -> list[str]:
    checked = run(root, "check", str(path))
    assert checked.returncode == 0, checked.stderr
    values = checked.stdout.split()[1:]
    return ["install", str(path), *values, "--approved-at", "2026-01-02 10:00"]


@pytest.fixture
def root(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    (repo / "docs/steering").mkdir(parents=True)
    (repo / "docs/steering/README.md").write_text("guide\n")
    for args in (
        ["init", "-q", "-b", "main"],
        ["add", "."],
        ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x"],
    ):
        subprocess.run(["git", "-C", str(repo), *args], check=True)
    return repo


@pytest.fixture
def live(root: Path) -> Path:
    assert run(root, *approve(root, draft(root, FIRST, "null"))).returncode == 0
    return root / "docs/steering/CURRENT.md"


def ack(root: Path, agent: str, steer: str = FIRST) -> subprocess.CompletedProcess[str]:
    return run(root, "ack", steer, "--agent", agent, "--note", "no change")


def test_first_install_records_the_approval_and_archives_nothing(live: Path) -> None:
    assert "owner_approved: yes, 2026-01-02 10:00 UTC" in live.read_text()
    assert not (live.parent / "archive").exists()


def test_replacement_keeps_the_old_bytes_and_starts_with_no_acknowledgements(
    root: Path, live: Path
) -> None:
    ack(root, "codex a")
    before = live.read_bytes()
    assert run(root, *approve(root, draft(root, SECOND, FIRST))).returncode == 0
    assert (live.parent / "archive" / f"{FIRST}.md").read_bytes() == before
    assert live.read_text().endswith("## Acknowledgement\n")


def test_missing_approval_is_refused(root: Path) -> None:
    path = draft(root, FIRST, "null")
    assert run(root, "install", str(path), "--expect-current", "absent").returncode != 0
    assert not (root / "docs/steering/CURRENT.md").exists()


def test_an_edit_after_approval_is_refused(root: Path) -> None:
    path = draft(root, FIRST, "null")
    command = approve(root, path)
    draft(root, FIRST, "null", " And publish.")
    result = run(root, *command)
    assert result.returncode and "changed after approval" in result.stderr


def test_an_acknowledgement_during_approval_blocks_the_swap(root: Path, live: Path) -> None:
    command = approve(root, draft(root, SECOND, FIRST))
    ack(root, "codex a")
    before = live.read_bytes()
    result = run(root, *command)
    assert result.returncode and "CURRENT.md changed" in result.stderr
    assert live.read_bytes() == before and not (live.parent / "archive").exists()


def test_a_second_first_steer_is_refused(root: Path) -> None:
    command = approve(root, draft(root, SECOND, "null"))
    assert run(root, *approve(root, draft(root, FIRST, "null"))).returncode == 0
    assert run(root, *command).returncode != 0


def test_an_archive_collision_changes_nothing(root: Path, live: Path) -> None:
    kept = live.parent / "archive" / f"{FIRST}.md"
    kept.parent.mkdir()
    kept.write_text("other")
    before = live.read_bytes()
    assert run(root, *approve(root, draft(root, SECOND, FIRST))).returncode != 0
    assert (live.read_bytes(), kept.read_text()) == (before, "other")


def test_simultaneous_acknowledgements_all_survive(root: Path, live: Path) -> None:
    names = [f"codex {n}" for n in range(8)]
    with ThreadPoolExecutor(8) as pool:
        assert all(r.returncode == 0 for r in pool.map(lambda n: ack(root, n), names))
    assert all(f"- {name} |" in live.read_text() for name in names)


def test_an_agent_replaces_only_its_own_line(root: Path, live: Path) -> None:
    for name in ("codex 1", "codex 10", "codex 1"):
        ack(root, name)
    lines = live.read_text().partition("## Acknowledgement\n")[2].splitlines()
    assert [line.split(" |")[0] for line in lines] == ["- codex 10", "- codex 1"]


def test_a_stale_id_is_refused(root: Path, live: Path) -> None:
    before = live.read_bytes()
    assert ack(root, "codex a", "2025-01-01-0900").returncode != 0
    assert live.read_bytes() == before


@pytest.mark.parametrize("extra", [" <success test>", " TBD", "\n" * 70])
def test_placeholders_and_long_drafts_are_refused(root: Path, extra: str) -> None:
    assert run(root, "check", str(draft(root, FIRST, "null", extra))).returncode != 0


def test_a_linked_worktree_uses_the_one_live_steer(root: Path, live: Path) -> None:
    linked = root.parent / "linked"
    subprocess.run(["git", "-C", str(root), "worktree", "add", "-q", str(linked)], check=True)
    assert run(linked, "where").stdout.strip() == str(live.parent)
    assert ack(linked, "claude in a worktree").returncode == 0
    assert "claude in a worktree" in live.read_text()


def test_facts_write_nothing(root: Path, live: Path) -> None:
    def state() -> dict[str, str]:
        files = [p for p in root.rglob("*") if p.is_file()]
        return {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}

    before = state()
    result = run(root, "facts", "24h")
    assert result.returncode == 0 and FIRST in result.stdout
    assert state() == before
