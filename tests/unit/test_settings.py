from pathlib import Path

import pytest
from pydantic import ValidationError

from src.config.settings import Settings

SAMPLE_ENV = Path(__file__).parents[2] / ".env.sample"


def test_sample_env_loads_and_applies_defaults_for_empty_values():
    settings = Settings.from_env_file(SAMPLE_ENV)

    assert settings.llm_base_model == "gpt-6-luna"
    assert settings.llm_client_model == ""  # empty in the sample -> default
    assert settings.live_sources == ""  # every source replays its fixtures
    assert settings.screen_max_jobs_per_call == 300
    assert settings.screen_round_seconds == 25
    assert (settings.user_daily_cost_usd, settings.daily_cost_ceiling_usd) == (0.50, 1.50)


def test_secrets_are_masked_when_printed():
    settings = Settings.from_env_file(SAMPLE_ENV)

    assert "sk-fake-replace-me" not in repr(settings)
    assert settings.openai_api_key.get_secret_value() == "sk-fake-replace-me"


def test_invalid_number_stops_startup(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SCREEN_MAX_JOBS_PER_CALL", "abc")

    with pytest.raises(ValidationError):
        Settings.from_env_file(None)


def test_production_without_secrets_fails_closed(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("APP_ENV", "production")

    with pytest.raises(ValidationError, match="UPLOAD_SIGNING_SECRET"):
        Settings.from_env_file(None)


def test_production_never_starts_without_login_or_over_plain_http(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("UPLOAD_SIGNING_SECRET", "a-secret")
    monkeypatch.setenv("PUBLIC_BASE_URL", "http://laburo.example.com")

    with pytest.raises(ValidationError) as raised:
        Settings.from_env_file(None)

    assert "DESCOPE_CONFIG_URL" in str(raised.value)
    assert "PUBLIC_BASE_URL starting with https://" in str(raised.value)


def test_production_starts_with_its_secrets_login_and_https(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("UPLOAD_SIGNING_SECRET", "a-secret")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://laburo.example.com")
    monkeypatch.setenv(
        "DESCOPE_CONFIG_URL",
        "https://api.descope.com/v1/apps/agentic/P1/M1/.well-known/openid-configuration",
    )

    assert Settings.from_env_file(None).app_env == "production"
