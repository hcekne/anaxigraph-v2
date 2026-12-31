"""Bounded CI declarations, without evaluating YAML expressions or running project code."""

from __future__ import annotations

import ast
import json
import re
from collections import deque
from pathlib import Path, PurePosixPath
from typing import Any

import yaml
from yaml.nodes import MappingNode, Node, ScalarNode, SequenceNode

from .discovery import capture_sources
from .redaction import SENSITIVE, redact

MAX_FILES, MAX_LOCAL_FILES, MAX_BYTES, MAX_JOBS, MAX_STEPS = 16, 8, 65_536, 30, 20
PROJECT_ID = "project"
_SCRIPT_PATH = re.compile(
    r"(?<![\w./-])(?:\./)?[A-Za-z0-9_./-]+\.(?:py|sh|bash|js|ts|mjs|cjs|json)\b"
)
_PYTHON_MODULE = re.compile(
    r"(?m)^[ \t]*(?:uv[ \t]+run[ \t]+)?python(?:3(?:\.\d+)?)?[ \t]+-m[ \t]+"
    r"([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*)(?=[ \t]|$)"
)
_UNSUPPORTED = {
    ".gitlab-ci.yml",
    "Jenkinsfile",
    "azure-pipelines.yml",
    "bitbucket-pipelines.yml",
    ".circleci/config.yml",
}


def _workflow(path: str) -> bool:
    parts = PurePosixPath(path).parts
    return (
        len(parts) == 3
        and parts[:2] == (".github", "workflows")
        and parts[-1].endswith((".yml", ".yaml"))
    )


def verification_entries(root: Path, files: dict[str, str], planned: list[str]) -> dict | None:
    """Find conventional verification scripts and literal local references without running them."""
    names = ("verify.sh", "verify-full.sh", "check.sh", "ci.sh")
    entries = [p for prefix in ("scripts/", "") for name in names if (p := prefix + name) in files]
    known = {path.rpartition("/")[0] for path in files}
    added = sorted({p.rpartition("/")[0] for p in planned} - known - {""})
    if not entries and not added:
        return None
    references: set[str] = set()
    unreadable = []
    for path in entries:
        try:
            source = capture_sources(root, [path], files, maximum=16_384)[path]
        except ValueError:
            unreadable.append(path)
            continue
        references.update(ref.removeprefix("./") for ref in _SCRIPT_PATH.findall(source))
    scripts = sorted((references & files.keys()) - set(entries))
    return {
        "entry_points": entries,
        "referenced_scripts": scripts[:8],
        "unreadable": unreadable,
        "new_directories": added[:8],
        "truncated": len(scripts) > 8 or len(added) > 8,
        "advice": "Inspect these paths for setup and fast checks before a long run. Confirm collection and inventory for new paths. Names and literal references alone cannot establish required CI scope.",
    }


def _guard(root: Node, limit: int = 20) -> bool:
    pending: list[tuple[Node, int, frozenset[int], bool]] = [(root, 0, frozenset(), False)]
    visited, truncated = 0, False
    while pending:
        node, depth, ancestors, literal_filter = pending.pop()
        visited += 1
        if id(node) in ancestors or depth > 30 or visited > 10_000:
            raise ValueError("YAML nesting, alias cycle or node budget exceeded")
        children = (
            [
                (part, literal)
                for key, value in node.value
                for part, literal in ((key, False), (value, key.value == "filters"))
            ]
            if isinstance(node, MappingNode)
            else [(child, False) for child in node.value]
            if isinstance(node, SequenceNode)
            else []
        )
        truncated |= (
            len(node.value) > limit
            if isinstance(node, (MappingNode, SequenceNode))
            else (len(node.value) > 300 and not literal_filter)
        )
        pending.extend(
            (child, depth + 1, ancestors | {id(node)}, literal) for child, literal in children
        )
    return truncated


def _mapping(node: Node | None) -> dict[str, Node]:
    if not isinstance(node, MappingNode):
        return {}
    result: dict[str, Node] = {}
    for key, value in node.value:
        if not isinstance(key, ScalarNode) or key.value in result:
            raise ValueError("YAML mapping keys must be distinct scalars")
        result[key.value] = value
    return result


def _scalar(node: Node | None, default: str = "") -> str:
    return redact(node.value) if isinstance(node, ScalarNode) else default


def _value(node: Node | None, limit: int = 20) -> Any:
    if isinstance(node, ScalarNode):
        return redact(node.value)
    if isinstance(node, SequenceNode):
        return [_value(child, limit) for child in node.value[:limit]]
    return {
        key: _value(value, limit)
        for key, value in list(_mapping(node).items())[:limit]
        if key not in {"env", "secrets"} and not SENSITIVE.search(key)
    }


def _sequence(node: Node | None) -> list[Node]:
    return node.value if isinstance(node, SequenceNode) else []


def _working_directory(data: dict[str, Node]) -> Node | None:
    run = _mapping(_mapping(data.get("defaults")).get("run"))
    return data.get("working-directory", run.get("working-directory"))


def _runner_partial(data: dict[str, Node]) -> bool:
    for value in (data.get("run"), data.get("uses"), _working_directory(data)):
        if value is not None and (
            not isinstance(value, ScalarNode) or _scalar(value) != value.value
        ):
            return True
    return False


def _filters(node: Node) -> dict:
    """Preserve literal path-selector groups rather than a truncated YAML string."""
    if not isinstance(node, ScalarNode) or "${{" in node.value:
        return {"status": "unknown", "reason": "Filter input is not a literal YAML declaration."}
    try:
        rules = yaml.compose(node.value, Loader=yaml.BaseLoader)
        if not isinstance(rules, MappingNode):
            raise ValueError("Filter groups must be a mapping")
        truncated = _guard(rules, limit=100)
        return {
            "status": "parsed",
            "rules": _value(rules, limit=100),
            "truncated": truncated,
            "groups_total": len(rules.value),
            "line": node.start_mark.line + 1,
        }
    except (yaml.YAMLError, ValueError, RecursionError):
        return {
            "status": "unknown",
            "reason": "Filter YAML exceeds safety or supported-shape bounds.",
        }


def _steps(node: Node | None, directory: str) -> list[dict]:
    result = []
    for child in _sequence(node)[:MAX_STEPS]:
        step = _mapping(child)
        fields = {
            key: _value(step[key])
            for key in ("id", "uses", "run", "if", "continue-on-error")
            if key in step
        }
        allowed = {
            "key",
            "path",
            "restore-keys",
            "name",
            "cache",
            "cache-dependency-path",
            "python-version",
            "node-version",
        }
        inputs = _mapping(step.get("with"))
        fields["with"] = {key: _value(value) for key, value in inputs.items() if key in allowed}
        if "filters" in inputs:
            projected = _filters(inputs["filters"])
            fields["with"]["filters"] = projected
            fields["inputs_partial"] = projected["status"] != "parsed" or projected.get(
                "truncated", False
            )
        if _runner_partial(step):
            fields["inputs_partial"] = True
        result.append(
            fields
            | {
                "line": child.start_mark.line + 1,
                "working_directory": _scalar(step.get("working-directory"), directory),
            }
        )
    return result


def _job(identity: str, node: Node, directory: str) -> dict:
    data = _mapping(node)
    directory = _scalar(_working_directory(data), directory)
    needs = data.get("needs")
    dependencies = (
        [_scalar(child) for child in _sequence(needs)[:MAX_JOBS]]
        if isinstance(needs, SequenceNode)
        else [_scalar(needs)]
        if needs
        else []
    )
    fields = {
        key: _value(data[key])
        for key in (
            "if",
            "strategy",
            "runs-on",
            "timeout-minutes",
            "concurrency",
            "environment",
            "uses",
            "outputs",
        )
        if key in data
    }
    steps = _sequence(data.get("steps"))
    captured_steps = _steps(data.get("steps"), directory)
    return fields | {
        "id": identity,
        "line": node.start_mark.line + 1,
        "needs": dependencies,
        "needs_dynamic": any("${{" in item for item in dependencies),
        "needs_truncated": len(_sequence(needs)) > MAX_JOBS,
        "working_directory": directory,
        "steps": captured_steps,
        "inputs_partial": _runner_partial(data)
        or any(step.get("inputs_partial") for step in captured_steps),
        "steps_total": len(steps),
        "steps_truncated": len(steps) > MAX_STEPS,
    }


def _declaration(source: str) -> tuple[dict[str, Node], bool]:
    node = yaml.compose(source, Loader=yaml.BaseLoader)
    if not isinstance(node, MappingNode):
        raise ValueError("CI configuration must be a YAML mapping")
    return _mapping(node), _guard(node)


def _calls(source: str) -> set[str]:
    """Read every job before the display limits and redaction used for CI reviews."""
    data, _ = _declaration(source)
    jobs = _mapping(data.get("jobs"))
    if not jobs or "<<" in data or "<<" in jobs:
        raise ValueError("Cannot determine workflow jobs")
    paths = set()
    for node in jobs.values():
        job = _mapping(node)
        if not job or "<<" in job or any(k != "uses" and k.lower() == "uses" for k in job):
            raise ValueError("Cannot determine workflow references")
        if "uses" in job:
            value = job["uses"]
            ref = value.value if isinstance(value, ScalarNode) else ""
            if ref.startswith("./") and "${{" not in ref:
                paths.add(ref[2:])
            elif not re.fullmatch(
                r"[\w.-]+/[\w.-]+/\.github/workflows/[^/@]+\.ya?ml@[\w./-]+", ref
            ):
                raise ValueError("Unknown reusable workflow reference")
    return paths


def local_workflows(root: Path, files: dict[str, str], entry: str) -> set[str] | None:
    """A partial list could hide changed test setup. Return no restriction in that case."""
    found: set[str] = set()

    def visit(path: str, parents: set[str]) -> None:
        if path in parents or not _workflow(path) or str(PurePosixPath(path)) != path:
            raise ValueError("Invalid local workflow path or cycle")
        if path in found:
            return
        if len(found) >= MAX_FILES:
            raise ValueError("Workflow file budget exceeded")
        found.add(path)
        source = capture_sources(root, [path], files, maximum=MAX_BYTES)[path]
        for target in _calls(source):
            visit(target, parents | {path})

    try:
        visit(entry, set())
        return found
    except (OSError, yaml.YAMLError, ValueError, RecursionError):
        return None


def _parse(path: str, source: str) -> dict:
    data, truncated = _declaration(source)
    if _workflow(path):
        jobs = _mapping(data.get("jobs"))
        directory = _scalar(_working_directory(data), ".")
        workflow = {
            "status": "parsed",
            "kind": "github-actions",
            "triggers": _value(data.get("on")),
            "values_truncated": truncated,
            "concurrency": _value(data.get("concurrency")),
            "jobs_total": len(jobs),
            "jobs_truncated": len(jobs) > MAX_JOBS,
            "jobs": [_job(key, value, directory) for key, value in list(jobs.items())[:MAX_JOBS]],
        }
        if _runner_partial(data):
            workflow["inputs_partial"] = True
        return workflow
    runs = _mapping(data.get("runs"))
    steps = _steps(runs.get("steps"), ".")
    return {
        "status": "parsed",
        "kind": "local-action",
        "using": _scalar(runs.get("using")),
        "values_truncated": truncated,
        "steps": steps,
        "inputs_partial": any(step.get("inputs_partial") for step in steps),
        "steps_total": len(_sequence(runs.get("steps"))),
        "steps_truncated": len(_sequence(runs.get("steps"))) > MAX_STEPS,
    }


def _capture(root: Path, files: dict[str, str], path: str, sources: list[dict]) -> dict:
    item = {"id": path, "path": path, "fingerprint": files[path], "status": "unknown"}
    if (root / path).lstat().st_size > MAX_BYTES:
        return item | {"reason": "CI file exceeds its 64 KiB capture budget.", "line_count": None}
    source = capture_sources(root, [path], files, maximum=MAX_BYTES)[path]
    lines = max(1, len(source.splitlines()))
    sources.append({"path": path, "fingerprint": files[path], "line_count": lines})
    if path in _UNSUPPORTED:
        return item | {"status": "unsupported", "line_count": lines}
    try:
        projected = _parse(path, source)
        if len(json.dumps(projected).encode()) > MAX_BYTES:
            return item | {
                "line_count": lines,
                "values_truncated": True,
                "reason": "Projected CI metadata exceeds its 64 KiB budget.",
            }
        return item | {"line_count": lines} | projected
    except (yaml.YAMLError, ValueError, RecursionError):
        return item | {
            "line_count": lines,
            "reason": "CI configuration could not be projected within YAML safety/shape bounds.",
        }


def _local_uses(item: dict) -> list[tuple[str, int]]:
    jobs = item.get("jobs", [])
    steps = item.get("steps", []) + [step for job in jobs for step in job["steps"]]
    return [
        (ref, entry["line"])
        for entry in jobs + steps
        if isinstance(ref := entry.get("uses"), str) and ref.startswith("./")
    ]


def _local_path(reference: str, files: dict[str, str]) -> str | None:
    relative = reference[2:].rstrip("/")
    if ".." in PurePosixPath(relative).parts:
        return None
    candidates = (
        (relative, relative + "/action.yml", relative + "/action.yaml")
        if relative
        else ("action.yml", "action.yaml")
    )
    return next(
        (path for path in candidates if path in files),
        None,
    )


def _related(
    root: Path, files: dict[str, str], pipelines: list[dict], sources: list[dict]
) -> list[dict]:
    seen = {item["id"] for item in pipelines}
    result: list[dict] = []
    pending = list(pipelines)
    while pending and len(result) < MAX_LOCAL_FILES:
        current = pending.pop(0)
        for reference, line in _local_uses(current):
            path = _local_path(reference, files)
            if path is None:
                current["inputs_partial"] = True
                current.setdefault("unresolved_local_line", line)
            elif path not in seen:
                seen.add(path)
                captured = _capture(root, files, path, sources)
                result.append(captured)
                pending.append(captured)
                if len(result) == MAX_LOCAL_FILES:
                    break
    return result


def _scripts(root: Path, files: dict[str, str], sources: list[dict]) -> dict:
    path = "package.json"
    if path not in files:
        return {"status": "unknown", "scripts": []}
    incomplete = {"status": "unknown", "scripts": [], "partial": True}
    if (root / path).lstat().st_size > MAX_BYTES:
        return incomplete
    source = capture_sources(root, [path], files, maximum=MAX_BYTES)[path]
    sources.append(
        {"path": path, "fingerprint": files[path], "line_count": max(1, len(source.splitlines()))}
    )
    try:
        data = json.loads(source)
    except (ValueError, RecursionError):
        return incomplete
    scripts = data.get("scripts", {}) if isinstance(data, dict) else None
    if not isinstance(scripts, dict):
        return incomplete
    captured: list[dict] = []
    result = {"status": "declared", "truncated": len(scripts) > 40, "scripts": captured}
    for name, value in list(scripts.items())[:40]:
        if not isinstance(value, str):
            result["partial"] = True
            continue
        label, command = redact(name, 100), redact(value)
        if label != name:
            result["partial"] = True
        captured.append(
            {
                "name": label,
                "command": command,
                "command_projected": command != value,
                "working_directory": ".",
                "evidence": [{"path": path, "line": 1}],
            }
        )
    return result


def _module_files(command: str, directory: str, files: dict, unknown: set[str]) -> set[str]:
    paths: set[str] = set()
    for module in _PYTHON_MODULE.findall(command):
        parent = PurePosixPath(directory)
        for part in module.split("."):
            parent /= part
            paths.add(str(parent / "__init__.py"))
        targets = {str(parent) + ".py", str(parent / "__main__.py")}
        if not targets & files.keys():
            unknown.add(module)
        paths.update(targets)
    return paths & files.keys()


def _import_paths(
    node: ast.Import | ast.ImportFrom, folder: PurePosixPath, directory: str
) -> set[str]:
    root = PurePosixPath(directory)
    bases = [root, folder]
    if isinstance(node, ast.Import):
        names = [alias.name for alias in node.names]
    else:
        if node.level:
            if node.level > len(folder.relative_to(root).parts):
                return set()
            bases = [folder if node.level == 1 else folder.parents[node.level - 2]]
        names = [node.module] if node.module else []
        names.extend(".".join(filter(None, (node.module, alias.name))) for alias in node.names)
    paths = {base / name.replace(".", "/") for name in names for base in bases}
    return {str(path) + ".py" for path in paths} | {str(path / "__init__.py") for path in paths}


def _script_imports(path: str, source: str, directory: str) -> set[str]:
    if not path.endswith(".py"):
        return set()
    try:
        tree = ast.parse(source)
    except (SyntaxError, RecursionError):
        return set()
    paths: set[str] = set()
    folder = PurePosixPath(path).parent
    lines = source.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        # Parse the original syntax, but never follow imports hidden in the projection.
        if any(redact(line, 1000) != line for line in lines[node.lineno - 1 : node.end_lineno]):
            continue
        paths.update(_import_paths(node, folder, directory))
    return paths


def _commands(items: list[dict], scripts: dict) -> list[tuple[str, str]]:
    commands = [(script["command"], script["working_directory"]) for script in scripts["scripts"]]
    for item in items:
        steps = item.get("steps", []) + [
            step for job in item.get("jobs", []) for step in job["steps"]
        ]
        commands.extend(
            (step["run"], step["working_directory"])
            for step in steps
            if isinstance(step.get("run"), str)
        )
    return commands


def _read_script(root: Path, path: str, files: dict, sources: list) -> tuple[dict, str]:
    item = {"path": path, "fingerprint": files[path], "status": "unknown"}
    if (root / path).lstat().st_size > 16_384:
        item["reason"] = "Script exceeds its 16 KiB source capture budget."
        return item, ""
    source = capture_sources(root, [path], files, maximum=16_384)[path]
    projected = "\n".join(redact(line, 1000) for line in source.splitlines())
    item.update(status="captured", source=projected, redacted=projected != source.rstrip("\n"))
    sources.append(
        {"path": path, "fingerprint": files[path], "line_count": max(1, len(source.splitlines()))}
    )
    return item, source


def _script_references(
    root: Path, items: list[dict], scripts: dict, files: dict, sources: list
) -> dict:
    captured: dict[str, tuple[dict, str]] = {}
    seen: set[tuple[str, str]] = set()
    pending: deque[tuple[str, str]] = deque()
    omitted: dict[str, None] = {}
    unresolved: set[str] = set()
    unknown: set[str] = set()

    def follow(command: str, directory: str, path: str = "", source: str = "") -> None:
        paths = {str(PurePosixPath(directory) / ref) for ref in _SCRIPT_PATH.findall(command)}
        if path:
            paths.update(_script_imports(path, source, directory))
        else:
            unresolved.update(paths - files.keys())
        modules = set()
        if not path or path.endswith((".bash", ".sh")):
            modules = _module_files(command, directory, files, unknown)
        for child in sorted(paths & files.keys()) + sorted(modules - paths):
            if (child, directory) not in seen and ".." not in PurePosixPath(child).parts:
                seen.add((child, directory))
                pending.append((child, directory))

    for command, directory in _commands(items, scripts):
        follow(command, directory)
    pending = deque(sorted(pending))
    # Two jobs can start the same script in different working directories.
    while pending:
        path, directory = pending.popleft()
        if path not in captured:
            if len(captured) >= 8:
                omitted[path] = None
                continue
            captured[path] = _read_script(root, path, files, sources)
        item, source = captured[path]
        if source:
            follow(item["source"], directory, path, source)
    result = {
        "files": [item for item, _ in captured.values()],
        "truncated": bool(omitted),
        "unresolved_paths": sorted(unresolved)[:10],
        "unresolved_paths_total": len(unresolved),
        "scope": "Bounded literal scripts and local Python imports; redacted text and dynamic references remain unresolved.",
    }
    # Unchanged requests retain their portable identity.
    if omitted:
        result.update(
            first_omitted_path=next(iter(omitted)),
            omitted_paths=list(omitted)[:8],
            omitted_paths_total=len(omitted),
        )
    if unknown:
        result.update(
            unresolved_modules=sorted(unknown)[:10], unresolved_modules_total=len(unknown)
        )
    return result


def capture_ci_evidence(
    root: Path, fingerprints: dict[str, str], pipeline_paths: list[str] | None = None
) -> dict:
    """Capture exact mapped declarations; expressions and remote actions stay opaque."""
    candidates = sorted(path for path in fingerprints if _workflow(path) or path in _UNSUPPORTED)
    if pipeline_paths is not None:
        if not isinstance(pipeline_paths, list) or any(
            not isinstance(path, str) for path in pipeline_paths
        ):
            raise ValueError("pipeline_paths must be a list of mapped CI paths")
        if len(set(pipeline_paths)) != len(pipeline_paths) or set(pipeline_paths) - set(candidates):
            raise ValueError("pipeline_paths contains duplicate or unknown CI paths")
        if pipeline_paths:
            candidates = pipeline_paths
    sources: list[dict] = []
    pipelines = [_capture(root, fingerprints, path, sources) for path in candidates[:MAX_FILES]]
    related = _related(root, fingerprints, pipelines, sources)
    scripts = _scripts(root, fingerprints, sources)
    return {
        "pipelines": pipelines or [{"id": PROJECT_ID, "status": "missing", "jobs": []}],
        "pipelines_total": len(candidates),
        "pipelines_truncated": len(candidates) > MAX_FILES,
        "local_references": related,
        "local_references_may_be_truncated": len(related) == MAX_LOCAL_FILES,
        "package_scripts": scripts,
        "script_references": _script_references(
            root, pipelines + related, scripts, fingerprints, sources
        ),
        "source_files": sources,
        "timings": {"status": "not_supplied"},
        "capture_limits": {
            "primary_files": MAX_FILES,
            "local_files": MAX_LOCAL_FILES,
            "file_bytes": MAX_BYTES,
            "jobs_per_file": MAX_JOBS,
            "steps_per_job": MAX_STEPS,
        },
        "limitations": [
            "GitHub declarations only; expressions and external action/reusable-workflow implementations were not evaluated.",
            "Bounded projections can omit jobs, steps, matrices and referenced files; flags and unknowns must remain visible.",
            "Environment/secret values are excluded and credential-related commands/URLs omitted; captured commands are never executed.",
            "No CI duration, critical-path or saved-time measurements were supplied.",
        ],
    }
