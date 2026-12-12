"""Opik tracing: on only when `OPIK_API_KEY` is set, a no-op otherwise.

The Opik SDK traces by default and would try to send to its cloud even without a key, so this
module turns it off as soon as it is imported; only `setup_tracing` turns it on. The server,
tests, CI and a user without an Opik account then run the same code with no network traffic.

The configuration goes into the SDK's in-memory session config, never into `~/.opik.config`:
the key stays where every other secret is, in the `.env` outside the repository.
"""

from opik.config import update_session_config
from opik.tracing_runtime_config import is_tracing_active, set_tracing_active

from src.config.settings import Settings

set_tracing_active(False)  # off until `setup_tracing` finds a key


def setup_tracing(settings: Settings, project: str = "") -> bool:
    """Send traces to Opik when there is a key; True when tracing is on.

    `project` overrides the settings' one (the evals trace to their own project), and with
    neither the environment names it, so local runs never mix with production's."""
    key = settings.opik_api_key.get_secret_value()
    if not key:
        set_tracing_active(False)
        return False
    update_session_config("api_key", key)
    if settings.opik_workspace:
        update_session_config("workspace", settings.opik_workspace)
    update_session_config(
        "project_name", project or settings.opik_project or f"laburo-match-{settings.app_env}"
    )
    set_tracing_active(True)
    return True


def tracing_on() -> bool:
    return is_tracing_active()
