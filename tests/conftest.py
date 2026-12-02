"""Shared pytest fixtures for isolated test execution."""

from pathlib import Path

import pytest

from auditor.config import get_settings

_ENV_VARS_TO_CLEAR = (
    "GEMINI_API_KEY",
    "GITHUB_TOKEN",
    "MODEL_NAME",
    "REQUEST_TIMEOUT_SECONDS",
    "MAX_RETRIES",
    "LOG_LEVEL",
    "RUNS_DIR",
    "MAX_FILE_SIZE_BYTES",
)


@pytest.fixture(autouse=True)
def isolated_test_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Clear auditor env vars and chdir to tmp_path so tests never read local .env."""
    for var in _ENV_VARS_TO_CLEAR:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.chdir(tmp_path)
    get_settings.cache_clear()
