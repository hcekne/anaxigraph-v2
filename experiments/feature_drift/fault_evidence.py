"""Interpret the same sampled faults during collection, scoring and read-only audits."""

from dataclasses import dataclass


@dataclass(frozen=True)
class FaultEvidence:
    planted: int | None
    caught: int | None
    missed: int | None
    unverified: int | None
    complete: bool


def _count(value: object) -> int | None:
    return value if type(value) is int and value >= 0 else None


def _verified(row: object) -> bool:
    if not isinstance(row, dict) or row.get("verification_error", False) is not False:
        return False
    if row.get("caught_by_suite") is True:
        return type(row.get("caught_by_selection")) is bool
    return row.get("caught_by_suite") is False and row.get("caught_by_selection", False) is False


def fault_evidence(value: object) -> FaultEvidence:
    """Old counts can stand alone. Any recorded details must support those counts."""
    data = value if isinstance(value, dict) else {}
    planted = _count(data.get("planted"))
    caught = _count(data.get("caught_by_suite"))
    missed = _count(data.get("missed_by_selection"))
    unknown = _count(data.get("unverified"))
    complete = (
        planted is not None
        and caught is not None
        and missed is not None
        and 0 < caught <= planted
        and missed <= caught
        and ("unverified" not in data or unknown == 0)
    )
    if "details" in data:
        rows = data["details"] if isinstance(data["details"], list) else []
        detected = [row for row in rows if _verified(row) and row["caught_by_suite"]]
        observed = sum(not row["caught_by_selection"] for row in detected)
        complete = (
            complete
            and len(rows) == planted
            and all(map(_verified, rows))
            and len(detected) == caught
            and observed == missed
        )
        # A known miss survives a bad total or a different trial failing to finish.
        if observed:
            missed = max(missed or 0, observed)
    return FaultEvidence(planted, caught, missed if complete or missed else None, unknown, complete)
