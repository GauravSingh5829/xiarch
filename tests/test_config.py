"""Tests for Settings configuration loading."""

from pathlib import Path

from auditor.config import Settings


def test_settings_defaults(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    for var in (
        "GEMINI_API_KEY",
        "GITHUB_TOKEN",
        "MODEL_NAME",
        "REQUEST_TIMEOUT_SECONDS",
        "MAX_RETRIES",
        "LOG_LEVEL",
        "RUNS_DIR",
    ):
        monkeypatch.delenv(var, raising=False)

    settings = Settings()

    assert settings.gemini_api_key is None
    assert settings.github_token is None
    assert settings.model_name == "gemini-2.5-flash"
    assert settings.request_timeout_seconds == 30.0
    assert settings.max_retries == 3
    assert settings.log_level == "INFO"
    assert settings.runs_dir == Path("runs")


def test_settings_loads_from_env_and_dotenv(monkeypatch, tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "GEMINI_API_KEY=dotenv-gemini-key\n"
        "GITHUB_TOKEN=dotenv-gh-token\n"
        "MODEL_NAME=gemini-2.5-pro\n"
        "REQUEST_TIMEOUT_SECONDS=45.5\n"
        "MAX_RETRIES=5\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MODEL_NAME", "env-override-model")

    settings = Settings()

    assert settings.gemini_api_key is not None
    assert settings.gemini_api_key.get_secret_value() == "dotenv-gemini-key"
    assert settings.github_token is not None
    assert settings.github_token.get_secret_value() == "dotenv-gh-token"
    assert settings.model_name == "env-override-model"
    assert settings.request_timeout_seconds == 45.5
    assert settings.max_retries == 5
