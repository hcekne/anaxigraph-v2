"""Show a failing pytest case in the CI log while the suite keeps running."""

import re


def pytest_exception_interact(report):
    # Running a reporting hook for passes would give input-free tests a coverage hit.
    if report.failed:
        # Keep parameter values and captured output out of the early notice.
        name = report.nodeid.partition("[")[0]
        phase = getattr(report, "when", "collection")
        location = (
            f"at {name}" if re.fullmatch(r"[\w./-]+\.py(?:::\w+)*", name) else "(see final report)"
        )
        print(f"\nTest failed during {phase} {location}", flush=True)
