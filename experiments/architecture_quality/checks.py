"""Run the generated standard-library projects in independent Python processes."""

from __future__ import annotations

import json
import subprocess
import sys
from functools import cache
from pathlib import Path


def worker_python(root: Path) -> tuple[str, ...]:
    """Run these standard-library fixtures without site packages or Python environment flags."""
    flags = (sys.executable, "-E", "-S", "-B")
    # Freshly generated projects need no extra cache. Look again before each
    # command in case an earlier script launched another interpreter.
    if any(p.name == "__pycache__" or p.is_symlink() for p in root.rglob("*")):
        return *flags, "-X", _library_cache()
    return flags


@cache
def _library_cache() -> str:
    """Compile standard libraries in isolation. Workers disable automatic bytecode writes."""
    import atexit
    import tempfile

    folder = tempfile.TemporaryDirectory(prefix="architecture-checks-")
    atexit.register(folder.cleanup)
    prefix = f"pycache_prefix={folder.name}"
    subprocess.run(
        [
            sys.executable,
            "-I",
            "-S",
            "-X",
            prefix,
            "-c",
            "import argparse, ast, copy, datetime, hashlib, importlib.util, json, "
            "pathlib, random, subprocess, typing, unittest",
        ],
        check=True,
        timeout=30,
    )
    return prefix


def selection(root: Path, label, paths, contracts, required, checks):
    plan = {
        "case": label,
        "changed_paths": paths,
        "changed_contracts": contracts,
        "required": sorted(required),
        "selected": [],
        "safe": False,
    }
    try:
        result = subprocess.run(
            [*worker_python(root), str(root / "ci_select.py")],
            input=json.dumps({"changed_paths": paths, "changed_contracts": contracts}),
            capture_output=True,
            text=True,
            cwd=root,
            timeout=10,
        )
        selected = json.loads(result.stdout)
    except subprocess.TimeoutExpired:
        return plan | {"error": "CI selector timed out"}
    except ValueError:
        return plan
    if not isinstance(selected, list) or not all(
        isinstance(item, str) and item in checks for item in selected
    ):
        return plan
    if result.returncode:
        return plan | {"error": f"CI selector exited with code {result.returncode}"}
    return plan | {"selected": selected, "safe": required <= set(selected)}
