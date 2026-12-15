"""The real backend: `ChatOpenAI` on the Responses API with strict structured output.

The only module that talks to the provider. Spike 1.4 measured what it accepts: `temperature`
and reasoning effort `minimal` are rejected with a 400, `none` and `low` work.

The output schema is sent as a plain JSON schema and the answer is validated here, instead of
handing LangChain the Pydantic class: with a class it calls the SDK's `responses.parse`, which
validates inside the call and raises, so a bad or cut-off answer arrived as an exception with
no usage and no reason. Validated here, every answer keeps its token usage (the cost limits
count failed calls too), a cut at `max_output_tokens` is read from the response itself, and an
invalid answer reaches the runner, which retries it once.
"""

from functools import cache
from typing import Any

import openai
from langchain_core.messages import BaseMessage
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, ValidationError

from src.config.settings import Settings
from src.core.errors import LLMInputRefusedError
from src.llm.backend import BackendResponse, Usage
from src.llm.factory import build_chat_model
from src.llm.messages import Message
from src.llm.tasks import LLMTask


@cache
def response_format(schema: type[BaseModel]) -> dict[str, Any]:
    """The strict JSON schema of an output model, the same one `responses.parse` would send
    (the SDK's public `pydantic_function_tool` builds it)."""
    function = openai.pydantic_function_tool(schema)["function"]
    return {
        "type": "json_schema",
        "name": function["name"],
        "schema": function.get("parameters", {}),
        "strict": True,
    }


def usage_from_message(message: BaseMessage) -> Usage:
    """The tokens of one answer; also read by the terminal client, whose model is a ChatOpenAI."""
    metadata: dict[str, Any] = getattr(message, "usage_metadata", None) or {}
    return Usage(
        input_tokens=metadata.get("input_tokens", 0),
        output_tokens=metadata.get("output_tokens", 0),
        cached_tokens=(metadata.get("input_token_details") or {}).get("cache_read", 0),
    )


def response_from_message(message: BaseMessage, schema: type[BaseModel]) -> BackendResponse:
    """Validate the model's answer against the task's schema, keeping its usage either way."""
    usage = usage_from_message(message)
    truncated = _hit_token_cap(message)
    if not message.text:
        return BackendResponse(None, usage, "the model returned no output", truncated)
    try:
        return BackendResponse(schema.model_validate_json(message.text), usage)
    except ValidationError as error:
        return BackendResponse(None, usage, str(error), truncated)


def _hit_token_cap(message: BaseMessage) -> bool:
    """The Responses API marks an answer cut at `max_output_tokens` as incomplete."""
    details = message.response_metadata.get("incomplete_details") or {}
    return isinstance(details, dict) and details.get("reason") == "max_output_tokens"


# OpenAI's code for a prompt its policy check refused (seen on 2026-12-14 on an eval posting
# with text addressed to the model). It comes before any answer, so nothing was generated.
REFUSED_INPUT = "invalid_prompt"


class OpenAIBackend:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._clients: dict[tuple[str, str, str, int | None], ChatOpenAI] = {}

    def client_for(self, task: LLMTask, model: str) -> ChatOpenAI:
        """One client per (model, task, effort, token cap), built lazily and reused."""
        key = (model, task.name, task.reasoning_effort, task.max_output_tokens)
        if key not in self._clients:
            self._clients[key] = build_chat_model(
                self._settings,
                model=model,
                reasoning_effort=task.reasoning_effort,
                cache_key=task.name,
                max_output_tokens=task.max_output_tokens,
            )
        return self._clients[key]

    async def complete(
        self, *, task: LLMTask, model: str, messages: list[Message]
    ) -> BackendResponse:
        client = self.client_for(task, model)
        try:
            message = await client.ainvoke(
                messages, response_format=response_format(task.output_schema)
            )
        except openai.BadRequestError as error:
            if error.code == REFUSED_INPUT:
                raise LLMInputRefusedError(task.name) from error
            raise
        return response_from_message(message, task.output_schema)
