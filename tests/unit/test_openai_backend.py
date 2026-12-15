import json
from typing import Any

import openai
import pytest
import respx
from openai.lib._parsing._responses import type_to_text_format_param
from pydantic import SecretStr

from src.config.settings import Settings
from src.core.errors import LLMInputRefusedError, LLMOutputError
from src.llm.backend import BackendResponse
from src.llm.openai_backend import OpenAIBackend, response_format
from src.llm.tasks import JOB_EXTRACTION, LLM_TASKS, REQUIREMENT_SPLIT
from src.models.requirement_split import AtomGroup, RequirementSplit

SETTINGS = Settings.from_env_file(None).model_copy(update={"openai_api_key": SecretStr("sk-test")})
RESPONSES_URL = "https://api.openai.com/v1/responses"
SPLIT = RequirementSplit(groups=[AtomGroup(key="r0", combinator="any", atoms=["React", "Vue"])])


def _response(text: str, status: str = "completed", output_tokens: int = 257) -> dict[str, Any]:
    """A Responses API body as OpenAI sends it, trimmed to what the SDK and LangChain read."""
    return {
        "id": "resp_1",
        "object": "response",
        "created_at": 1764720000,
        "model": "gpt-6-luna",
        "status": status,
        "incomplete_details": {"reason": "max_output_tokens"} if status == "incomplete" else None,
        "output": [
            {
                "type": "message",
                "id": "msg_1",
                "role": "assistant",
                "status": status,
                "content": [{"type": "output_text", "text": text, "annotations": []}],
            }
        ],
        "usage": {
            "input_tokens": 3269,
            "input_tokens_details": {"cached_tokens": 3254},
            "output_tokens": output_tokens,
            "output_tokens_details": {"reasoning_tokens": 0},
            "total_tokens": 3269 + output_tokens,
        },
        "parallel_tool_calls": True,
        "tool_choice": "auto",
        "tools": [],
    }


async def _complete(respx_mock: respx.MockRouter, body: dict[str, Any]) -> BackendResponse:
    respx_mock.post(RESPONSES_URL).respond(json=body)
    return await OpenAIBackend(SETTINGS).complete(
        task=REQUIREMENT_SPLIT, model="gpt-6-luna", messages=[("user", "requirements")]
    )


async def test_a_valid_answer_is_validated_here_with_its_usage(respx_mock: respx.MockRouter):
    response = await _complete(respx_mock, _response(SPLIT.model_dump_json()))

    assert response.parsed == SPLIT
    assert (response.usage.input_tokens, response.usage.output_tokens) == (3269, 257)
    assert response.usage.cached_tokens == 3254
    sent = json.loads(respx_mock.calls.last.request.content)
    assert sent["text"]["format"] == response_format(RequirementSplit)  # the strict schema


async def test_an_answer_cut_at_the_output_cap_is_truncated_and_keeps_its_usage(
    respx_mock: respx.MockRouter,
):
    """The SDK's `parse` would raise here and the 1,500 tokens paid would go uncounted."""
    response = await _complete(
        respx_mock, _response('{"groups": [{"combin', status="incomplete", output_tokens=1500)
    )

    assert response.parsed is None and response.truncated
    assert response.usage.output_tokens == 1500


async def test_an_invalid_answer_reaches_the_runner_instead_of_raising(
    respx_mock: respx.MockRouter,
):
    response = await _complete(respx_mock, _response('{"groups": "not a list"}'))

    assert response.parsed is None and not response.truncated
    assert "groups" in response.error  # the runner shows this to the model on its retry


def _bad_request(code: str) -> dict[str, Any]:
    """A 400 body as OpenAI sends it (the refusal seen on 2026-12-14, message trimmed)."""
    return {
        "error": {
            "code": code,
            "message": "Invalid prompt: your prompt was flagged as potentially violating ...",
            "param": None,
            "type": "invalid_request_error",
        }
    }


async def test_an_input_the_provider_refuses_is_a_domain_error_handled_like_a_failed_answer(
    respx_mock: respx.MockRouter,
):
    respx_mock.post(RESPONSES_URL).respond(400, json=_bad_request("invalid_prompt"))

    with pytest.raises(LLMInputRefusedError) as raised:
        await OpenAIBackend(SETTINGS).complete(
            task=REQUIREMENT_SPLIT, model="gpt-6-luna", messages=[("user", "requirements")]
        )

    assert isinstance(raised.value, LLMOutputError)  # every caller of a failed answer copes
    assert raised.value.error_code == "LLM_INPUT_REFUSED"
    assert respx_mock.calls.call_count == 1  # never retried: nothing was generated


async def test_any_other_bad_request_is_left_as_it_is(respx_mock: respx.MockRouter):
    """A malformed request is our bug, not the input's: it must stay loud."""
    respx_mock.post(RESPONSES_URL).respond(400, json=_bad_request("invalid_value"))

    with pytest.raises(openai.BadRequestError):
        await OpenAIBackend(SETTINGS).complete(
            task=REQUIREMENT_SPLIT, model="gpt-6-luna", messages=[("user", "requirements")]
        )


def test_the_schema_sent_is_the_one_the_sdk_parse_would_send():
    for task in LLM_TASKS.values():
        assert response_format(task.output_schema) == type_to_text_format_param(task.output_schema)


def test_the_client_uses_the_responses_api_with_the_task_settings():
    client = OpenAIBackend(SETTINGS).client_for(JOB_EXTRACTION, "gpt-6-luna")

    assert client.model_name == "gpt-6-luna"
    assert client.use_responses_api is True
    assert client.reasoning == {"effort": JOB_EXTRACTION.reasoning_effort} == {"effort": "none"}
    assert client.model_kwargs == {"prompt_cache_key": "job_extraction"}
    assert client.max_retries == 2


def test_the_task_output_cap_reaches_the_request():
    client = OpenAIBackend(SETTINGS).client_for(JOB_EXTRACTION, "gpt-6-luna")

    payload = client._get_request_payload([("user", "a posting")])  # pyright: ignore[reportPrivateUsage]

    assert payload["max_output_tokens"] == JOB_EXTRACTION.max_output_tokens == 4000


def test_the_same_client_is_reused_and_a_different_model_gets_its_own():
    backend = OpenAIBackend(SETTINGS)

    first = backend.client_for(JOB_EXTRACTION, "gpt-6-luna")

    assert backend.client_for(JOB_EXTRACTION, "gpt-6-luna") is first
    assert backend.client_for(JOB_EXTRACTION, "gpt-6-sol") is not first
