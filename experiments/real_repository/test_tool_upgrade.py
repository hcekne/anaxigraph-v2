"""Exercise the documented migration and one later update against a private wheel directory."""

import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path


def _offer(index, version):
    """A tiny stand-in that prints the version built into the installed executable."""
    name = f"demo_tool-{version}"
    dist = name + ".dist-info/"
    with zipfile.ZipFile(index / f"{name}-py3-none-any.whl", "x") as out:
        out.writestr("demo_tool.py", f"def main(): print('{version}')\n")
        out.writestr(
            dist + "METADATA", f"Metadata-Version: 2.1\nName: demo-tool\nVersion: {version}\n"
        )
        out.writestr(
            dist + "WHEEL", "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n"
        )
        out.writestr(dist + "entry_points.txt", "[console_scripts]\ndemo-tool = demo_tool:main\n")
        out.writestr(
            dist + "RECORD", "".join(f"{p},,\n" for p in out.namelist() + [dist + "RECORD"])
        )


def test_guided_upgrade_replaces_an_exact_pin_and_accepts_a_later_patch(tmp_path):
    guide = (Path(__file__).parents[2] / "docs/usage.md").read_text()
    section = guide.split("## Upgrading from 1.0.0", 1)[1].split("\n## ", 1)[0]
    # Only copy the operation and version floor to the fixture. Never run Markdown as shell.
    step = re.search(r"uv tool (install|upgrade) '?anaxigraph(>=1\.1\.0)?'?(?=[\s\x60])", section)
    assert step
    index = tmp_path / "wheels"
    index.mkdir()
    exe = tmp_path / "bin" / "demo-tool"
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(tmp_path),
        # These same-size fixture scripts can be installed within one timestamp tick.
        "PYTHONDONTWRITEBYTECODE": "1",
        "UV_PYTHON": sys.executable,
        "UV_TOOL_DIR": str(tmp_path / "tools"),
        "UV_TOOL_BIN_DIR": str(exe.parent),
        "UV_CACHE_DIR": str(tmp_path / "cache"),
        "UV_FIND_LINKS": str(index),
        "UV_NO_INDEX": "1",
        "UV_NO_CONFIG": "1",
        "UV_OFFLINE": "1",
    }

    def observed(operation, requirement=""):
        subprocess.run(
            ["uv", "tool", operation, "demo-tool" + requirement],
            env=env,
            cwd=tmp_path,
            check=True,
            timeout=20,
        )
        return subprocess.check_output([exe], env=env, cwd=tmp_path, text=True, timeout=10).strip()

    _offer(index, "1.0.0")
    assert observed("install", "==1.0.0") == "1.0.0"
    _offer(index, "1.1.0")
    assert observed(step[1], step[2] or "") == "1.1.0"
    _offer(index, "1.1.1")
    assert observed("upgrade") == "1.1.1"
