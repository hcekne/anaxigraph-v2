"""Read worker settings and validate one model choice without launching a provider."""

from __future__ import annotations

import os
import tomllib
from pathlib import Path
from typing import Any


def _configured_model() -> str:
    """Read only the Codex model name from local settings."""
    directory = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
    try:
        config = tomllib.loads((directory / "config.toml").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    name = config.get("profile", "")
    profiles = config.get("profiles", {})
    profile = (
        profiles.get(name, {}) if isinstance(profiles, dict) and isinstance(name, str) else None
    )
    if not isinstance(profile, dict):
        raise ValueError("Invalid Codex profile in config.toml")
    return _model(profile.get("model", config.get("model", "")))


def _model(value: Any) -> str:
    if not isinstance(value, str) or len(value) > 150:
        raise ValueError("model must be a CLI model name, or blank for its configured default")
    return value


def worker_settings(value: Any) -> dict[str, Any]:
    """Validate a stage, fallback or reviewer without binding a machine-specific default."""
    if not isinstance(value, dict) or value.get("provider", "codex") not in ("codex", "claude"):
        raise ValueError("Each model worker must choose provider codex or claude")
    provider = value.get("provider", "codex")
    selected = {"provider": provider, "model": _model(value.get("model", ""))}
    effort = value.get("reasoning_effort")
    if effort is not None:
        if provider != "codex" or effort not in ("low", "medium", "high", "xhigh"):
            raise ValueError(
                "reasoning_effort is low, medium, high or xhigh for Codex workers only"
            )
        selected["reasoning_effort"] = effort
    return selected


def selected_worker(value: dict[str, Any]) -> dict[str, Any]:
    selected = worker_settings(value)
    if selected["provider"] == "codex" and not selected["model"]:
        selected["model"] = _configured_model()
    return selected
