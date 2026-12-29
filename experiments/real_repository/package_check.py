"""Advise the caller on the next check after a Python package upload. Read evidence only."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from packaging.utils import canonicalize_name, parse_sdist_filename, parse_wheel_filename

# An experimental budget for waiting on the index, excluding the cost of each read.
DELAYS = (2, 4, 8, 16, 30)


def _identity(filename):
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.+-]*", filename):
        raise ValueError("Invalid distribution filename")
    if filename.endswith(".whl"):
        return parse_wheel_filename(filename)[:2]
    return parse_sdist_filename(filename)


def _artifacts(files):
    expected = {f["name"]: f["sha256"] for f in files}
    if (
        len(expected) != len(files)
        or len(expected) != 2
        or any(not re.fullmatch("[0-9a-f]{64}", v) for v in expected.values())
    ):
        raise ValueError("Expected two distinct distributions and their SHA-256 digests")
    return expected


def _listed(page, project, version, expected):
    if (
        canonicalize_name(page["name"]) != project
        or not isinstance(page["files"], list)
        or not page["files"]
    ):
        raise ValueError("Missing or unrelated package listing")
    found = set()
    for item in page["files"]:
        filename = item["filename"]
        name, release = _identity(filename)
        if name != project:
            raise ValueError("Listing contains another package")
        if release != version:
            continue
        if filename in found or filename not in expected:
            raise ValueError("Unexpected or repeated distribution for this version")
        if item.get("yanked", False) is not False:
            raise ValueError(f"Index withdrew {filename}")
        if item["hashes"]["sha256"] != expected[filename]:
            raise ValueError(f"Index digest differs from the build for {filename}")
        found.add(filename)
    return found == expected.keys()


def _next(manifest, observations):
    if observations.keys() - {"listings", "downloads", "installed"}:
        raise ValueError("Unknown observation or a failure needs review")
    expected = _artifacts(manifest["artifacts"])
    wheels = [name for name in expected if name.endswith(".whl")]
    if len(wheels) != 1:
        raise ValueError("Expected one wheel and one source archive")
    wheel = wheels[0]
    project, version = _identity(wheel)
    if str(version) != manifest["version"] or any(
        _identity(filename) != (project, version) for filename in expected
    ):
        raise ValueError("Manifest filenames and version disagree")

    pages = observations["listings"]
    if not isinstance(pages, list) or not 1 <= len(pages) <= len(DELAYS) + 1:
        raise ValueError("Supply the listing history within the retry budget")
    for number, page in enumerate(pages, 1):
        if _listed(page, project, version, expected):
            if number != len(pages):
                raise ValueError("Listing repeated after the files were available")
            break
    else:
        if "downloads" in observations or "installed" in observations:
            raise ValueError("Verification started without the complete listing")
        if len(pages) > len(DELAYS):
            raise ValueError("Listing still incomplete after the final check")
        return {"action": "retry_listing", "after_seconds": DELAYS[len(pages) - 1]}

    if "downloads" not in observations and "installed" not in observations:
        return {"action": "download", "files": sorted(expected)}
    if _artifacts(observations["downloads"]) != expected:
        raise ValueError("Downloaded bytes differ from the build")
    if "installed" not in observations:
        return {"action": "install", "wheel": wheel, "sha256": expected[wheel]}

    installed = observations["installed"]
    if type(installed["exit_code"]) is not int or installed["exit_code"] != 0:
        raise ValueError("Installation failed or its exit code is invalid")
    if installed["wheel_sha256"] != expected[wheel]:
        raise ValueError("Installation report refers to another wheel")
    if (
        canonicalize_name(installed["name"]) != project
        or installed["version"] != manifest["version"]
    ):
        raise ValueError(f"Installed package does not match {project} {version}")
    if installed["behavior_passed"] is not True:
        raise ValueError("Installed behavior check did not pass")
    return {"action": "reported_passed", "wheel": wheel, "sha256": expected[wheel]}


def check(manifest: dict, observations: dict) -> dict:
    """The caller supplies a trusted build manifest and ordered observations of one upload."""
    try:
        return _next(manifest, observations)
    except KeyError as error:
        return {"action": "stop", "reason": f"Missing evidence for {error.args[0]}"}
    except (TypeError, AttributeError, ValueError) as error:
        return {"action": "stop", "reason": str(error)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("observations", type=Path)
    args = parser.parse_args()
    result = check(json.loads(args.manifest.read_text()), json.loads(args.observations.read_text()))
    print(json.dumps(result, indent=2))
    # An intermediate action must never turn a verification step green.
    if result["action"] != "reported_passed":
        raise SystemExit(1 if result["action"] == "stop" else 2)


if __name__ == "__main__":
    main()
