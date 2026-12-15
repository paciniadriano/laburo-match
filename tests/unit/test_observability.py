import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from opik import config as opik_config
from opik.config import OpikConfig
from pydantic import SecretStr

from src.config.settings import Settings
from src.core.observability import setup_observability, tracing_on

SAMPLE = Settings.from_env_file(Path(__file__).parents[2] / ".env.sample")


@pytest.fixture(autouse=True)
def _fresh_opik_state(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The SDK's config and switch are global to the process: leave them as found (off)."""
    monkeypatch.setattr(opik_config, "_SESSION_CACHE_DICT", {})
    yield
    setup_observability(SAMPLE)  # no key: off again


def _with(**fields: object) -> Settings:
    return SAMPLE.model_copy(update=fields)


def test_tracing_is_off_without_a_key():
    assert tracing_on() is False  # off from import, before any setup
    assert setup_observability(_with(opik_api_key=SecretStr(""))) is False
    assert tracing_on() is False


def test_a_key_turns_it_on_with_the_settings_workspace_and_project():
    settings = _with(
        opik_api_key=SecretStr("opik-test-key"),
        opik_project="laburo-match-dev",
        opik_workspace="ws",
    )

    assert setup_observability(settings) is True

    config = OpikConfig()
    assert tracing_on() is True
    assert (config.api_key, config.workspace, config.project_name) == (
        "opik-test-key",
        "ws",
        "laburo-match-dev",
    )


def test_evals_trace_to_their_own_project_and_the_environment_names_the_default():
    key = SecretStr("opik-test-key")

    setup_observability(_with(opik_api_key=key, opik_project=""))
    assert OpikConfig().project_name == "laburo-match-local"

    setup_observability(
        _with(opik_api_key=key, opik_project="laburo-match-dev"), "laburo-match-eval"
    )
    assert OpikConfig().project_name == "laburo-match-eval"


@pytest.mark.parametrize("entry", ["src.server", "evals.run_eval"])
def test_importing_an_entry_point_starts_no_reporting_analytics_or_update_check(entry: str):
    """`import opik` starts Sentry outside pytest, so this runs in a plain subprocess."""
    probe = (
        f"import {entry}, sentry_sdk, fastmcp\n"
        "from opik.config import OpikConfig\n"
        "print(sentry_sdk.is_initialized(), OpikConfig().analytics_enable,"
        " fastmcp.settings.check_for_updates)"
    )
    # Without pytest's variables, and without the switches this process got when it imported
    # `src`: the child must set them itself, or the test would pass whatever the code does.
    switches = ("OPIK_SENTRY_ENABLE", "OPIK_ANALYTICS_ENABLE", "FASTMCP_CHECK_FOR_UPDATES")
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("PYTEST") and key not in switches
    }
    result = subprocess.run(
        [sys.executable, "-c", probe], capture_output=True, text=True, env=env, check=True
    )
    assert result.stdout.split() == ["False", "False", "off"]
