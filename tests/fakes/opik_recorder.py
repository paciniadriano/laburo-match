"""Record Opik traces in memory, with nothing sent anywhere.

Tracing is turned on with a fake key, as the server would with a real one, and the SDK's online
processor (the one that sends to Opik) is switched off, so the SDK's own local emulator is the
only place traces reach. Its URL points at a closed local port: even a send that slipped
through could not leave the machine.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import opik
from opik.api_objects.local_recording import _LocalRecordingHandle
from opik.config import update_session_config
from opik.message_processing.processors.online_message_processor import OpikMessageProcessor
from pydantic import SecretStr

from src.config.settings import Settings
from src.core.observability import setup_observability

SAMPLE_ENV = Path(__file__).resolve().parents[2] / ".env.sample"


@contextmanager
def recording_traces(capture_pii: bool = False) -> Iterator[_LocalRecordingHandle]:
    settings = Settings.from_env_file(SAMPLE_ENV).model_copy(
        update={
            "opik_api_key": SecretStr("opik-test-key"),
            "opik_project": "laburo-match-test",
            "obs_capture_pii": capture_pii,
            "upload_signing_secret": SecretStr("test-secret"),
        }
    )
    update_session_config("url_override", "http://127.0.0.1:9/")
    setup_observability(settings)
    client = opik.get_global_client()
    for processor in client.__internal_api__message_processor__._processors:  # noqa: SLF001
        if isinstance(processor, OpikMessageProcessor):
            processor._is_active = False  # noqa: SLF001
    try:
        with opik.record_traces_locally(client) as recorded:
            yield recorded
    finally:
        setup_observability(Settings.from_env_file(SAMPLE_ENV))  # no key: off again
