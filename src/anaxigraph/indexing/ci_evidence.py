"""Bounded CI declarations, without evaluating YAML expressions or running project code."""

from __future__ import annotations

import ast
import json
import re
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


def _parse(path: str, source: str) -> dict:
    node = yaml.compose(source, Loader=yaml.BaseLoader)
    if not isinstance(node, MappingNode):
        raise ValueError("CI configuration must be a YAML mapping")
    truncated = _guard(node)
    data = _mapping(node)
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


def _script_imports(path: str, source: str, files: dict[str, str]) -> set[str]:
    if not path.endswith(".py"):
        return set()
    try:
        tree = ast.parse(source)
    except (SyntaxError, RecursionError):
        return set()
    names: set[str] = set()
    lines = source.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        # Parse the original syntax, but never follow imports hidden in the projection.
        if any(redact(line, 1000) != line for line in lines[node.lineno - 1 : node.end_lineno]):
            continue
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif node.module and not node.level:
            names.add(node.module)
            names.update(node.module + "." + alias.name for alias in node.names)
    candidates = {name.replace(".", "/") + ".py" for name in names}
    candidates.update(str(PurePosixPath(path).parent / name) for name in tuple(candidates))
    return candidates & files.keys()


def _command_scripts(items: list[dict], scripts: dict, files: dict) -> tuple[list[str], list[str]]:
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
    paths = {
        str(PurePosixPath(directory) / path)
        for command, directory in commands
        for path in _SCRIPT_PATH.findall(command)
    }
    present = {path for path in paths if path in files and ".." not in PurePosixPath(path).parts}
    return sorted(present), sorted(paths - present)


def _script_references(
    root: Path, items: list[dict], scripts: dict, files: dict, sources: list
) -> dict:
    captured: list[dict] = []
    seen: set[str] = set()
    pending, unresolved = _command_scripts(items, scripts, files)
    while pending and len(captured) < 8:
        path = pending.pop(0)
        if path in seen:
            continue
        seen.add(path)
        item = {"path": path, "fingerprint": files[path], "status": "unknown"}
        if (root / path).lstat().st_size <= 16_384:
            source = capture_sources(root, [path], files, maximum=16_384)[path]
            projected = "\n".join(redact(line, 1000) for line in source.splitlines())
            item |= {
                "status": "captured",
                "source": projected,
                "redacted": projected != source.rstrip("\n"),
            }
            sources.append(
                {
                    "path": path,
                    "fingerprint": files[path],
                    "line_count": max(1, len(source.splitlines())),
                }
            )
            children = _script_imports(path, source, files) | {
                child.removeprefix("./")
                for child in _SCRIPT_PATH.findall(projected)
                if child.removeprefix("./") in files
            }
            pending.extend(sorted(children - seen))
        else:
            item["reason"] = "Script exceeds its 16 KiB source capture budget."
        captured.append(item)
    omitted = list(dict.fromkeys(path for path in pending if path not in seen))
    limit = (
        {"first_omitted_path": omitted[0], "omitted_paths_total": len(omitted)} if omitted else {}
    )
    return {
        "files": captured,
        "truncated": bool(omitted),
        **limit,
        "unresolved_paths": unresolved[:10],
        "unresolved_paths_total": len(unresolved),
        "scope": "Bounded literal scripts and local Python imports; redacted text and dynamic references remain unresolved.",
    }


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
