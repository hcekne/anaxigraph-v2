"""A caller runs the installation. Advice only reads the supplied observations."""

import hashlib
import json
import subprocess
import sys
import zipfile
from copy import deepcopy

import pytest

from . import package_check
from .package_check import check

WHEEL = "offer_total-1.1.0-py3-none-any.whl"
SDIST = "offer_total-1.1.0.tar.gz"


def listing(artifacts):
    return {
        "name": "offer-total",
        "files": [
            {"filename": row["name"], "hashes": {"sha256": row["sha256"]}, "yanked": False}
            for row in artifacts
        ],
    }


def old():
    return listing([{"name": "offer_total-1.0.0.tar.gz", "sha256": "0" * 64}])


@pytest.fixture
def built():
    return {
        "version": "1.1.0",
        "artifacts": [{"name": WHEEL, "sha256": "a" * 64}, {"name": SDIST, "sha256": "b" * 64}],
    }


def test_only_the_read_has_a_retry_budget(built):
    pages = []
    for expected in (2, 4, 8, 16, 30):
        pages.append(old())
        assert check(built, {"listings": pages}) == {
            "action": "retry_listing",
            "after_seconds": expected,
        }
    ready = listing(built["artifacts"])
    assert check(built, {"listings": pages + [ready]})["action"] == "download"
    assert check(built, {"listings": pages + [old()]})["action"] == "stop"
    assert check(built, {"listings": pages + [old(), ready]})["action"] == "stop"
    assert check(built, {"listings": [ready, ready]})["action"] == "stop"
    assert check(built, {"listings": [old()], "downloads": built["artifacts"]})["action"] == "stop"


def test_partial_listing_can_refresh_but_a_conflict_must_stop_immediately(built):
    partial = listing(built["artifacts"][:1])
    ready = listing(built["artifacts"])
    assert check(built, {"listings": [partial]})["action"] == "retry_listing"
    assert check(built, {"listings": [partial, ready]})["action"] == "download"
    partial["files"][0]["hashes"]["sha256"] = "c" * 64
    assert check(built, {"listings": [partial, ready]})["action"] == "stop"


@pytest.mark.parametrize(
    "change",
    [
        {"filename": "offer_total-1.1.0-py2-none-any.whl"},
        {"filename": "another-1.1.0.tar.gz"},
        {"filename": "../" + WHEEL},
        {"hashes": {}},
        {"yanked": True},
        {"yanked": "withdrawn"},
        {"yanked": ""},
    ],
)
def test_unexpected_file_or_missing_digest_is_not_a_reason_to_wait(built, change):
    page = listing(built["artifacts"])
    page["files"][0].update(change)
    assert check(built, {"listings": [page]})["action"] == "stop"


def test_never_install_after_missing_or_mismatched_downloads(built):
    downloads = built["artifacts"]
    ready = listing(downloads)
    wrong = deepcopy(downloads)
    wrong[1]["sha256"] = "0" * 64
    for bad in (wrong, downloads[:1], downloads + downloads, None):
        assert check(built, {"listings": [ready], "downloads": bad})["action"] == "stop"
    ready["files"].append(ready["files"][0])
    assert check(built, {"listings": [ready]})["action"] == "stop"


def test_incomplete_manifest_or_prior_errors_stop_the_sequence(built):
    ready = listing(built["artifacts"])
    observations = {"listings": [ready]}
    for change in (
        {"version": "1.0.0"},
        {"artifacts": built["artifacts"][:1]},
        {"artifacts": built["artifacts"] + built["artifacts"]},
        {"artifacts": [built["artifacts"][0], {"name": "other-1.1.0.zip", "sha256": "c" * 64}]},
    ):
        assert check(built | change, observations)["action"] == "stop"
    assert check(built, observations | {"error": "already failed"})["action"] == "stop"
    assert check(built, observations | {"installed": {}})["action"] == "stop"
    changed = deepcopy(built)
    changed["artifacts"][0]["sha256"] = "c" * 64
    assert check(changed, observations)["action"] == "stop"


@pytest.mark.parametrize(
    "wrong",
    [
        {"wheel_sha256": "c" * 64},
        {"version": "1.0.0"},
        {"name": "other"},
        {"exit_code": 1},
        {"exit_code": False},
        {"behavior_passed": False},
        {"behavior_passed": 1},
    ],
)
def test_a_healthy_old_install_or_failed_behavior_cannot_confirm_the_release(built, wrong):
    observations = {
        "listings": [listing(built["artifacts"])],
        "downloads": built["artifacts"],
        "installed": {
            "wheel_sha256": "a" * 64,
            "name": "offer_total",
            "version": "1.1.0",
            "exit_code": 0,
            "behavior_passed": True,
            **wrong,
        },
    }
    assert check(built, observations)["action"] == "stop"


def test_cli_installs_only_the_fixture_wheel_once_after_the_listing_refreshes(tmp_path):
    # Only this fixture constructs and executes code. No package index or network is needed.
    index = tmp_path / "index"
    index.mkdir()
    with zipfile.ZipFile(index / WHEEL, "x") as out:
        prefix = "offer_total-1.1.0.dist-info/"
        out.writestr("offer_total.py", "def total(values): return sum(values)\n")
        out.writestr(
            prefix + "METADATA", "Metadata-Version: 2.1\nName: offer-total\nVersion: 1.1.0\n"
        )
        out.writestr(
            prefix + "WHEEL", "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n"
        )
        out.writestr(
            prefix + "RECORD", "".join(f"{p},,\n" for p in out.namelist() + [prefix + "RECORD"])
        )
    (index / SDIST).write_bytes(b"source archive fixture")
    files = [
        {"name": p.name, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
        for p in index.iterdir()
    ]
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"version": "1.1.0", "artifacts": files}))
    evidence = tmp_path / "observations.json"
    inputs = {"listings": [old()]}

    def advise(status):
        evidence.write_text(json.dumps(inputs))
        result = subprocess.run(
            [sys.executable, "-I", package_check.__file__, manifest, evidence],
            text=True,
            capture_output=True,
            cwd=tmp_path,
            timeout=15,
        )
        assert result.returncode == status, result.stderr
        return json.loads(result.stdout)

    assert advise(2)["action"] == "retry_listing"
    inputs["listings"].append(listing(files))
    inputs["downloads"] = [
        {"name": name, "sha256": hashlib.sha256((index / name).read_bytes()).hexdigest()}
        for name in advise(2)["files"]
    ]
    decision = advise(2)
    assert decision["wheel"] == WHEEL
    target = tmp_path / "installed"
    subprocess.run(
        [
            "uv",
            "pip",
            "install",
            "--offline",
            "--no-config",
            "--no-index",
            "--no-deps",
            "--no-cache",
            "--target",
            target,
            index / WHEEL,
        ],
        cwd=tmp_path,
        check=True,
        timeout=30,
        capture_output=True,
    )
    command = (
        "import sys, importlib.metadata as m; sys.path.insert(0, sys.argv[1]); "
        "from offer_total import total; print(m.version('offer-total')); assert total([4, 8]) == 12"
    )
    trial = subprocess.run(
        [sys.executable, "-I", "-S", "-c", command, target],
        cwd=tmp_path,
        text=True,
        capture_output=True,
        timeout=15,
    )
    inputs["installed"] = {
        "name": "offer-total",
        "version": trial.stdout.strip(),
        "wheel_sha256": hashlib.sha256((index / WHEEL).read_bytes()).hexdigest(),
        "exit_code": trial.returncode,
        "behavior_passed": trial.returncode == 0,
    }
    assert advise(0)["action"] == "reported_passed"
    inputs["installed"]["version"] = "1.0.0"
    assert advise(1)["action"] == "stop"
