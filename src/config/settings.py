"""Typed settings read from the environment.

The real `.env` lives outside the repo; `ENV_FILE_PATH` points to it. Values are validated when
the settings are built, so a typo such as `SCREEN_MAX_JOBS_PER_CALL=abc` stops the server at
startup instead of failing in the middle of a tool call. Secrets are `SecretStr`: printing or
logging them shows `**********`.
"""

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal, Self

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_LOCAL_DB = "postgresql+psycopg://laburo:laburo@localhost:5432/laburo"
_LOCAL_TEST_DB = "postgresql+psycopg://laburo:laburo@localhost:5432/laburo_test"


class Settings(BaseSettings):
    # An empty value (`LLM_CLIENT_MODEL=`) means "not set", so the default applies.
    # Unknown variables are ignored: the real .env may hold settings for other tools.
    model_config = SettingsConfigDict(env_ignore_empty=True, extra="ignore")

    # --- Environment ---
    app_env: Literal["local", "production"] = "local"

    # --- HTTP server ---
    server_host: str = "127.0.0.1"  # the container sets 0.0.0.0; compose publishes loopback only
    server_port: int = Field(default=8000, ge=1, le=65535)

    # --- Database ---
    database_url: str = _LOCAL_DB
    test_database_url: str = _LOCAL_TEST_DB
    # Connections this process may open, whatever the number of workers: each one holds a
    # connection for milliseconds, never while a model answers (see `release_connection`).
    db_pool_size: int = Field(default=10, gt=0)

    # --- LLM ---
    openai_api_key: SecretStr = SecretStr("")
    llm_base_model: str = "gpt-6-luna"
    llm_client_model: str = ""  # empty = base model

    # --- Sources ---
    serpapi_api_key: SecretStr = SecretStr("")
    # Searches of the plan never spent by the server: room for the playground, for searches
    # running at the same time and for any delay before the account shows a search.
    serpapi_min_searches_left: int = Field(default=50, ge=0)
    # No Get on Board page starts after this many seconds of one fetch, which runs while the
    # user waits (a search, or list_jobs confirming jobs before showing them). Every category
    # read in full took 5.5-5.9 s on 2026-12-15; a person's roles ask 2-4 of them.
    getonbrd_fetch_seconds: float = Field(default=12, gt=0)
    # Names of the sources that call their real API, comma-separated. Empty = every source
    # replays its recorded fixtures, so a fresh checkout never spends a paid quota by accident.
    live_sources: str = ""

    # --- Observability ---
    opik_api_key: SecretStr = SecretStr("")
    opik_project: str = ""
    opik_workspace: str = ""
    obs_capture_pii: bool = False

    # --- Security ---
    upload_signing_secret: SecretStr = SecretStr("")
    public_base_url: str = "http://localhost:8000"
    # The Well-Known URL of the Descope MCP Server (".../.well-known/openid-configuration").
    # Production serves only callers with a token Descope issued for it; local mode has no auth.
    descope_config_url: str = ""

    # --- Limits and tuning ---
    max_new_jobs_per_search: int = Field(default=300, gt=0)  # a safety limit, not a target
    # A round of screen_batch ends after this many seconds: the user waits ~30 s.
    screen_round_seconds: float = Field(default=25, gt=0)
    screen_max_jobs_per_call: int = Field(default=300, gt=0)  # a safety limit per round
    claim_stale_seconds: int = Field(default=300, gt=0)
    draft_lease_seconds: int = Field(default=300, gt=0)
    slow_tool_warning_seconds: int = Field(default=30, gt=0)
    # Jobs screened at once by one screen_batch call; a first round judges about this many. One
    # worker uses ~19k tokens per minute (measured 2026-12-03), so 45 keeps two users screening
    # at the same time under the OpenAI organization's 2M tokens per minute. Raise it when the
    # organization's limit grows.
    llm_concurrency: int = Field(default=45, gt=0)
    extraction_batch_size: int = Field(default=1, gt=0)
    linking_chunk_size: int = Field(default=15, gt=0)
    job_max_age_days: int = Field(default=60, gt=0)  # some sources keep postings open for months
    # The radius around where someone lives when they name no distance ("I live in Quilmes").
    default_max_commute_km: int = Field(default=30, gt=0)

    # --- Cost control (production only; local mode has no limits) ---
    # What one user may spend on the model per UTC day; a normal busy day costs ~$0.20 and a
    # new user's first search up to ~$0.30 (measured on the dev database, 2026-12-15).
    user_daily_cost_usd: float = Field(default=0.50, gt=0)
    # What the whole server may spend per UTC day, so strangers can never spend it all.
    daily_cost_ceiling_usd: float = Field(default=1.50, gt=0)
    user_daily_searches: int = Field(default=10, gt=0)  # each may spend SerpApi credits
    user_daily_cv_uploads: int = Field(default=3, gt=0)  # each new CV is stored (up to 5 MB)
    max_users: int = Field(default=10, gt=0)  # accounts; sign-up is open

    @classmethod
    def from_env_file(cls, env_file: str | Path | None) -> Self:
        """Build the settings from one env file (`None` = environment variables only)."""
        # pyright does not see pydantic-settings' `_env_file` argument in the synthesized __init__.
        return cls(_env_file=env_file)  # pyright: ignore[reportCallIssue]

    @property
    def live_source_names(self) -> set[str]:
        """`LIVE_SOURCES` as a set of lowercase names, tolerating spaces and repeats."""
        return {name.strip().lower() for name in self.live_sources.split(",") if name.strip()}

    @model_validator(mode="after")
    def _production_needs_secrets(self) -> Self:
        """Fail closed: production never starts without its secrets, without login, or over
        plain HTTP (a bearer token sent in clear text is anyone's who reads it)."""
        if self.app_env == "production":
            missing = [
                name.upper()
                for name in ("openai_api_key", "upload_signing_secret")
                if not getattr(self, name).get_secret_value()
            ]
            if not self.descope_config_url:
                missing.append("DESCOPE_CONFIG_URL")
            if not self.public_base_url.startswith("https://"):
                missing.append("PUBLIC_BASE_URL starting with https://")
            if missing:
                raise ValueError(f"APP_ENV=production requires: {', '.join(missing)}")
        return self


@lru_cache
def get_settings() -> Settings:
    """Build the settings once per process, from the file named by `ENV_FILE_PATH`."""
    return Settings.from_env_file(os.environ.get("ENV_FILE_PATH") or None)
