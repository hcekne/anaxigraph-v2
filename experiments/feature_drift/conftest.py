import pytest

# The scenario and track folders hold the benchmark's hidden tests and the candidate seed; the repository's own
# test run must not collect them. The harness runs them explicitly against a candidate.
collect_ignore = ["scenario", "tracks"]


@pytest.fixture
def sample_pytest_plugins(monkeypatch):
    """The tiny test projects borrow our interpreter and need only pytest-cov."""
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
    monkeypatch.setenv("PYTEST_PLUGINS", "pytest_cov.plugin")
