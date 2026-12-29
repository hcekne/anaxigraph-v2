"""Common redaction for bounded runner and package script declarations."""

import re

SENSITIVE = re.compile(
    r"(?i)secret|password|authorization|api[_-]?key|credential|\btoken\b|\blogin\b"
)
_URL = re.compile(r"(?:https?|ssh|git\+https?)://[^\s'\"<>]+", re.I)
_TOKEN = re.compile(r"\b(?:sk-|ghp_|github_pat_|xox[bap]-|AKIA)[A-Za-z0-9_\-]+")
_ASSIGNMENT = re.compile(r"\b([A-Za-z_][A-Za-z_0-9]*)=(?:\"[^\"]*\"|'[^']*'|[^\s;]+)")


def redact(value: str, limit: int = 300) -> str:
    if SENSITIVE.search(value):
        return "[credential-related text omitted]"
    value = _ASSIGNMENT.sub(r"\1=[value omitted]", value)
    return _TOKEN.sub("[credential omitted]", _URL.sub("[URL omitted]", value))[:limit]
