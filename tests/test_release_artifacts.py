"""Release evidence describes validated built bytes and rejects mismatched archives."""

import hashlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest
import yaml


@pytest.fixture
def release(tmp_path):
    spec = importlib.util.spec_from_file_location(
        "release_artifacts", Path(__file__).parents[1] / "scripts/release_artifacts.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    source = tmp_path / "source"
    package = source / "src/anaxigraph"
    package.mkdir(parents=True)
    contents = {
        "__init__.py": b'__version__ = "1.0.0"\n',
        "analysis/catalog/patterns.json": b"[]",
        "interfaces/mcp.py": b"def create_mcp(): pass\n",
        "interfaces/cli.py": b"def main(): pass\n",
        "recorder/__init__.py": b"",
        **{
            f"interfaces/assets/{name}": b"asset"
            for name in ("index.html", "styles.css", "app.js", "ci.js")
        },
    }
    for name, content in contents.items():
        path = package / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    project = b'[project]\nname="anaxigraph"\nversion="1.0.0"\nlicense="Apache-2.0"\n'
    for name, data in {
        "pyproject.toml": project,
        "README.md": b"# AnaxiGraph\n",
        "LICENSE": b"Apache License\nVersion 2.0\n",
        "uv.lock": b'[[package]]\nname="anaxigraph"\nversion="1.0.0"\n',
    }.items():
        (source / name).write_bytes(data)
    metadata = (
        b"Metadata-Version: 2.4\nName: anaxigraph\nVersion: 1.0.0\n"
        b"License-Expression: Apache-2.0\nDescription-Content-Type: text/markdown\n"
        b"\n# AnaxiGraph\n"
    )
    wheel = {f"anaxigraph/{name}": content for name, content in contents.items()}
    wheel.update(
        {
            "anaxigraph-1.0.0.dist-info/METADATA": metadata,
            "anaxigraph-1.0.0.dist-info/licenses/LICENSE": (source / "LICENSE").read_bytes(),
            "anaxigraph-1.0.0.dist-info/entry_points.txt": b"[console_scripts]\nanaxigraph = anaxigraph.interfaces.cli:main\n",
        }
    )
    sdist = {f"anaxigraph-1.0.0/src/anaxigraph/{name}": data for name, data in contents.items()}
    sdist.update(
        {
            f"anaxigraph-1.0.0/{name}": (source / name).read_bytes()
            for name in ("LICENSE", "README.md", "pyproject.toml")
        }
    )
    sdist["anaxigraph-1.0.0/PKG-INFO"] = metadata
    dist = tmp_path / "dist"
    dist.mkdir()

    def build():
        with zipfile.ZipFile(dist / "anaxigraph-1.0.0-py3-none-any.whl", "w") as archive:
            for name, data in wheel.items():
                archive.writestr(name, data)
        with tarfile.open(dist / "anaxigraph-1.0.0.tar.gz", "w:gz") as archive:
            for name, data in sdist.items():
                member = tarfile.TarInfo(name)
                member.size = len(data)
                archive.addfile(member, io.BytesIO(data))

    def run(commit="a" * 40):
        build()
        module.write_release(dist, commit, tmp_path / "output", root=source)

    return module, source, dist, wheel, sdist, run


def test_manifest_and_checksums_identify_exact_built_distributions(release, tmp_path):
    _, _, dist, _, _, run = release
    run()
    manifest = json.loads((tmp_path / "output/source-manifest.json").read_text())
    expected = [
        {"name": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        for path in sorted(dist.iterdir())
    ]
    assert manifest == {
        "version": "1.0.0",
        "source_repository": "hcekne/anaxigraph-v2",
        "source_commit": "a" * 40,
        "artifacts": expected,
    }
    assert (tmp_path / "output/SHA256SUMS").read_text() == "".join(
        f"{item['sha256']}  {item['name']}\n" for item in expected
    )


@pytest.mark.parametrize(
    "fault",
    [
        "version",
        "metadata-version",
        "asset",
        "legacy",
        "sdist-legacy",
        "traversal",
        "readme",
        "commit",
        "ambiguous",
    ],
)
def test_invalid_release_never_writes_evidence(release, tmp_path, fault):
    _, source, dist, wheel, sdist, run = release
    if fault == "version":
        (source / "src/anaxigraph/__init__.py").write_text('__version__ = "0.9.1"\n')
    elif fault == "metadata-version":
        key = "anaxigraph-1.0.0.dist-info/METADATA"
        wheel[key] = wheel[key].replace(b"Version: 1.0.0", b"Version: 0.9.1")
    elif fault == "asset":
        del wheel["anaxigraph/interfaces/assets/styles.css"]
    elif fault == "legacy":
        wheel["anaxigraph/semantic_lease_claim.py"] = b"legacy = True\n"
    elif fault == "sdist-legacy":
        sdist["anaxigraph-1.0.0/src/legacy/__init__.py"] = b"legacy = True\n"
    elif fault == "traversal":
        sdist["../outside"] = b"unsafe"
    elif fault == "readme":
        wheel["anaxigraph-1.0.0.dist-info/METADATA"] += b"stale README\n"
    elif fault == "ambiguous":
        (dist / "anaxigraph-0.9.1-py3-none-any.whl").touch()
    with pytest.raises(ValueError):
        run("not-a-commit" if fault == "commit" else "a" * 40)
    assert not (tmp_path / "output").exists()


def test_archive_links_and_size_limit_are_rejected(release, tmp_path, monkeypatch):
    module, _, _, _, _, _ = release
    archive = tmp_path / "linked.tar.gz"
    with tarfile.open(archive, "w:gz") as output:
        member = tarfile.TarInfo("symlink")
        member.type, member.linkname = tarfile.SYMTYPE, "/etc/passwd"
        output.addfile(member)
    with pytest.raises(ValueError, match="Invalid archive member"):
        module.archive_files(archive)
    monkeypatch.setattr(module, "MAX_BYTES", 1)
    with pytest.raises(ValueError, match="Invalid archive"):
        module.archive_files(archive)


# Execute the CI steps with an isolated package and controlled command outputs.
# The real build and uvx install run in the workflow on both Python versions.
COMMANDS = r"""
uv() {
    if [[ "$1" == build ]]; then
        [[ "$2" == "$RUNNER_TEMP/"* && "$2" != "$PWD"* ]] || return 75
        [[ "$3" == --out-dir && "$4" == "$PWD/dist" ]] || return 76
        [[ -f "$2/pyproject.toml" && ! -e "$2/untracked.py" ]] || return 77
        cmp "$2/src/anaxigraph/__init__.py" src/anaxigraph/__init__.py || return 78
        touch "$2/build-in-progress"
        if [[ "$FAULT" == build ]]; then return 79; fi
        return 0
    fi
    [[ "$1 $2" == "run pytest" && "$ANAXIGRAPH_RECORDER_TEST_PATH" == "$RECORDER" ]] || return 70
    [[ "$*" == *"cache_dir=$RUNNER_TEMP/installed-cache"* ]] || return 73
    touch ran-recorder
    if [[ "$FAULT" == installed ]]; then return 74; fi
}
uvx() {
    case "$4" in
        --version) echo "$REPORTED" ;;
        tests) echo "$RECORDER"; if [[ "$FAULT" == lookup ]]; then return 72; fi ;;
        scan) touch scanned ;;
        request)
            if [[ "$5" == patterns ]]; then
                python -c 'import json; print(json.dumps({"packet":{"catalogue":[0]*133}}))'
            else
                echo '{"scope":[],"packet":{"pipeline_ids":["project"]}}'
                if [[ "$FAULT" == changed ]]; then echo bad >> dist/*.whl; fi
                if [[ "$FAULT" == extra ]]; then touch dist/unverified.whl; fi
            fi ;;
        *) return 71 ;;
    esac
}
"""


@pytest.mark.parametrize(
    "fault",
    [
        "",
        "build",
        "revision",
        "missing",
        "version",
        "source",
        "stale",
        "lookup",
        "installed",
        "changed",
        "extra",
    ],
)
def test_main_ci_exercises_only_the_validated_install_and_keeps_the_tested_bytes(
    release, tmp_path, fault
):
    module, source, dist, _, _, build = release
    build()
    subprocess.run(["git", "init", "-q"], cwd=source, check=True)
    subprocess.run(["git", "add", "."], cwd=source, check=True)
    revision = subprocess.check_output(["git", "write-tree"], cwd=source, text=True).strip()
    (source / "untracked.py").touch()
    dist.rename(source / "dist")
    (source / "scripts").mkdir()
    shutil.copy(module.__file__, source / "scripts")
    package = source / "src/anaxigraph"
    installed = shutil.copytree(package, tmp_path / "site-packages/anaxigraph")
    if fault == "source":
        installed = package
    if fault == "stale":
        (installed / "interfaces/cli.py").write_text("def main(): return 1\n")
    if fault == "missing":
        # Represents a dashboard asset absent from both built archives.
        (package / "interfaces/assets/workspace.js").write_text("required()")
    workflow = Path(__file__).parents[1] / ".github/workflows/ci.yml"
    steps = yaml.safe_load(workflow.read_text())["jobs"]["v2"]["steps"]
    [suites] = [s for s in steps if s.get("id") == "suites"]
    script = "scripts/ci/run_suites.sh"
    assert suites["run"] == f"bash {script}"
    verify, upload = steps[-2:]
    assert (
        upload["uses"].startswith("actions/upload-artifact@") and upload["with"]["path"] == "dist/*"
    )
    assert all("if" not in step and "continue-on-error" not in step for step in (verify, upload))
    env = os.environ | {
        "GITHUB_SHA": "a" * 40 if fault == "revision" else revision,
        "PATH": str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"],
        "RUNNER_TEMP": str(tmp_path),
        "FAULT": fault,
        "RECORDER": str(installed / "recorder"),
        "REPORTED": "anaxigraph 0.9.1" if fault == "version" else "anaxigraph 1.0.0",
    }
    runner = (workflow.parents[2] / script).read_text()
    for commands, args in [(runner, [script, "package"]), (verify["run"], [])]:
        result = subprocess.run(
            ["bash", "-c" if args else "-ec", COMMANDS + commands, *args],
            cwd=source,
            env=env,
            capture_output=True,
            text=True,
            timeout=20,
        )
        if result.returncode:
            break
    assert (result.returncode == 0) == (not fault), result
    assert not (source / "build-in-progress").exists()
    reached_scan = fault in {"", "extra", "changed"}
    assert (source / "ran-recorder").exists() == (reached_scan or fault == "installed")
    assert (source / "scanned").exists() == reached_scan
