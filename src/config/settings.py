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
    # The letter writer and editor: the user, reading blind, would send this model's letter in
    # 5 of 5 postings and none of the base model's (2026-12-11). Any priced model works.
    llm_draft_model: str = "gpt-6.2-sol"
    # One model request must leave room inside a ~30 s tool call (hosts cut at 60 s).
    llm_request_timeout_seconds: float = Field(default=45, gt=0)
    llm_max_retries: int = Field(default=2, ge=0)  # the SDK retries 429, 5xx and timeouts

    # --- Outbound HTTP (one shared client: sources, the SerpApi account check) ---
    # Every call has a deadline: a slow third party must not hold a tool call hostage.
    http_timeout_seconds: float = Field(default=10, gt=0)
    http_connect_timeout_seconds: float = Field(default=5, gt=0)

    # --- Sources ---
    serpapi_api_key: SecretStr = SecretStr("")
    # Searches of the plan never spent by the server: room for the playground, for searches
    # running at the same time and for any delay before the account shows a search.
    serpapi_min_searches_left: int = Field(default=50, ge=0)
    # No Get on Board page starts after this many seconds of one fetch, which runs while the
    # user waits (a search, or list_jobs confirming jobs before showing them). Every category
    # read in full took 5.5-5.9 s on 2026-12-15; a person's roles ask 2-4 of them.
    getonbrd_fetch_seconds: float = Field(default=12, gt=0)
    # Each role pages while its last page came full, up to this many pages, each one a paid
    # search: Front-End in Argentina ended at page 2 (17 jobs) when paged to its end.
    google_jobs_max_pages: int = Field(default=3, gt=0)
    # A slow Google Jobs answer costs at most this long (roles are asked in parallel).
    google_jobs_timeout_seconds: float = Field(default=20, gt=0)
    # No new page of a role starts after this long (measured pages took 0.7-1.1 s).
    google_jobs_depth_seconds: float = Field(default=10, gt=0)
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
    # The Discovery URL Descope shows for the MCP Server (".../.well-known/openid-configuration").
    # Production serves only callers with a token Descope issued for it; local mode has no auth.
    descope_config_url: str = ""

    # --- Limits and tuning ---
    max_new_jobs_per_search: int = Field(default=300, gt=0)  # a safety limit, not a target
    # A round of screen_batch ends after this many seconds: the user waits ~30 s.
    screen_round_seconds: float = Field(default=25, gt=0)
    screen_max_jobs_per_call: int = Field(default=300, gt=0)  # a safety limit per round
    claim_stale_seconds: int = Field(default=300, gt=0)
    # A job that still needs extraction starts only while this much of the round is left.
    # Measured on 2026-12-03 (real model): an extraction takes 9-11 s (p50, max 21), split and
    # linking ~2.5 s each; with 60 workers the window let 11 more jobs finish after the opening
    # wave, for 3 extractions cut at the deadline (paid and lost). A cut late start costs no
    # attempt (see `round.py`), only that one call.
    extraction_expected_seconds: float = Field(default=15, gt=0)
    # A draft_application call starts a model step only while a whole one fits in this budget,
    # then returns `in_progress` (hosts cut at 60 s). A step that started is never cut: a cut
    # one would be paid for again by the next call, forever if it always took longer.
    draft_call_seconds: float = Field(default=25, gt=0)
    # What a step is expected to take: measured on 2026-12-09, write 4.5-5.8 s, edit 4.7-5.3 s;
    # 8 leaves room for a slower answer and lets a whole draft (~20 s) fit in one call.
    draft_step_expected_seconds: float = Field(default=8, gt=0)
    slow_tool_warning_seconds: int = Field(default=30, gt=0)
    # Jobs screened at once by one screen_batch call; a first round judges about this many. One
    # worker uses ~19k tokens per minute (measured 2026-12-03), so 45 keeps two users screening
    # at the same time under the OpenAI organization's 2M tokens per minute. Raise it when the
    # organization's limit grows.
    llm_concurrency: int = Field(default=45, gt=0)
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

    @property
    def draft_lease_seconds(self) -> float:
        """How long a draft call holds its draft: longer than any live call (its budget, then a
        step that started just in time and its one retry, each cut at the request timeout), so
        only a dead process loses its lease, and the next call resumes after this long. Derived,
        so raising the call budget can never leave a live call without its lease."""
        return self.draft_call_seconds + 2 * self.llm_request_timeout_seconds

    @model_validator(mode="after")
    def _budgets_leave_time_to_work(self) -> Self:
        """A budget no smaller than the step it waits for would never start one: every draft
        call would answer `in_progress` forever, every round would skip extraction."""
        if self.draft_step_expected_seconds >= self.draft_call_seconds:
            raise ValueError("DRAFT_STEP_EXPECTED_SECONDS must be below DRAFT_CALL_SECONDS")
        if self.extraction_expected_seconds >= self.screen_round_seconds:
            raise ValueError("EXTRACTION_EXPECTED_SECONDS must be below SCREEN_ROUND_SECONDS")
        return self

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
