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


def test_the_sample_names_every_setting_and_nothing_else():
    """A setting missing from the sample is one nobody knows to tune; a sample line that is no
    setting is one somebody tunes for nothing."""
    lines = SAMPLE_ENV.read_text().splitlines()
    named = {line.split("=")[0] for line in lines if line and not line.startswith("#")}

    assert named == {name.upper() for name in Settings.model_fields}


def test_the_draft_lease_outlasts_any_live_call_whatever_the_budget(
    monkeypatch: pytest.MonkeyPatch,
):
    default = Settings.from_env_file(SAMPLE_ENV)
    monkeypatch.setenv("DRAFT_CALL_SECONDS", "40")  # the environment wins over any file

    raised = Settings.from_env_file(None)

    assert default.draft_lease_seconds == 25 + 2 * 45
    assert raised.draft_lease_seconds == 40 + 2 * 45


@pytest.mark.parametrize(
    ("budget", "step"),
    [
        ("DRAFT_CALL_SECONDS", "DRAFT_STEP_EXPECTED_SECONDS"),
        ("SCREEN_ROUND_SECONDS", "EXTRACTION_EXPECTED_SECONDS"),
    ],
)
def test_a_budget_that_could_never_start_a_step_stops_startup(
    monkeypatch: pytest.MonkeyPatch, budget: str, step: str
):
    """Every draft call would answer `in_progress` forever, or no round would extract."""
    monkeypatch.setenv(budget, "10")
    monkeypatch.setenv(step, "10")

    with pytest.raises(ValidationError, match=f"{step} must be below {budget}"):
        Settings.from_env_file(None)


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
