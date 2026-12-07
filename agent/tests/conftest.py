from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
GRAPHS = REPO / "simulation" / "data" / "graphs"
G7 = GRAPHS / "open100_7.json"


@pytest.fixture(autouse=True)
def _no_api_key(monkeypatch):
    """Normal tests never reach the API, even if a key is set in the environment."""
    if not getattr(_no_api_key, "keep", False):
        monkeypatch.setenv("TAKWEEN_TESTING", "1")


def pytest_configure(config):
    """--basetemp lives under outputs/agent (system temp may be locked down); make sure the parent exists."""
    (REPO / "outputs" / "agent").mkdir(parents=True, exist_ok=True)
