"""`make client`: a terminal chat over the MCP server (`python -m client.main [--url URL]`)."""

import argparse
import asyncio
import time
from functools import partial
from uuid import uuid4

from fastmcp import Client
from langchain_core.messages import BaseMessage, SystemMessage

from client.agent import ChatModel, run_turn
from client.display import show_tool_result
from client.input import InputBox
from client.prompts import prompt_names, prompt_text
from client.tools import to_model_tools
from client.tracing import CLIENT_PROJECT, TracedModel, TracedTools, traced_turn
from src.config.settings import Settings, get_settings
from src.core.observability import flush_traces, setup_observability
from src.llm.factory import build_chat_model

REASONING_EFFORT = "low"

# The program prints the totals, the cards and the drafts from the tools' structured results, so
# links and quotes reach the user exactly as the server verified them. The recipes ask a host to
# present them; here that is already done, and the model reads only what it acts on
# (`display.for_model`): with the whole result it showed every card and draft twice.
CLIENT_RULES = (
    "You are the terminal assistant of laburo-match. After every screen_batch, list_jobs and "
    "draft_application the program prints the results itself, with totals, links, quotes, the "
    "draft and the disclaimer: never list the cards, jobs, totals or the draft again, even when "
    "instructions say to present them. Reply with what the printout lacks: after screen_batch, "
    "the profile questions and common gaps as one numbered list when there are any; after "
    "list_jobs, only the offers (next page, explain a card, a question about one), never its "
    "counts again; after a draft, only whether they want changes or it is ready, and that "
    "when they send it they tell you 'I sent it', or paste it if they changed it. When the user "
    "asks for jobs, call search_jobs right away: review the profile only if they ask. Answer in "
    "the user's language."
)


def build_model(settings: Settings, tools: list[dict]) -> ChatModel:
    name = settings.llm_client_model or settings.llm_base_model
    chat = build_chat_model(
        settings, model=name, reasoning_effort=REASONING_EFFORT, cache_key="client"
    )
    bound: ChatModel = chat.bind_tools(tools)  # pyright: ignore[reportAssignmentType]
    return TracedModel(bound, name, REASONING_EFFORT)


async def resolve_prompt_command(mcp: Client, line: str) -> str:
    """`/prompt NAME` becomes the prompt's text, to run as this turn's message. Without a valid
    name it prints the available ones and returns "" (nothing to send to the model)."""
    name = line.removeprefix("/prompt").strip()
    names = await prompt_names(mcp)
    if name not in names:
        print(f"Usage: /prompt NAME. Available: {', '.join(names)}")
        return ""
    return await prompt_text(mcp, name)


async def chat_loop(model: ChatModel, mcp: Client, system_prompt: str) -> None:
    history: list[BaseMessage] = [SystemMessage(system_prompt)]
    tools = TracedTools(mcp)
    session = uuid4().hex  # the Opik thread of this chat's turns
    box = InputBox()
    print(
        'laburo-match. Tell it what you want in your own words, for example "find me jobs" '
        "(the first time it sets up your profile from your CV). Enter sends, Alt+Enter adds a "
        "line break. /quit leaves."
    )
    while True:
        line = await box.read()
        if line is None:
            break
        if line in {"/quit", "/exit"}:
            break
        if not line:
            continue
        started = time.monotonic()
        try:
            if line.startswith("/prompt"):
                line = await resolve_prompt_command(mcp, line)
                if not line:
                    continue
            turn = partial(run_turn, model, tools, history, line, show_tool_result, on_status=print)
            answer = await traced_turn(session, line, turn)
            # The wait the user felt, end to end: the number the ~30 s target is about.
            print(f"{answer}\n({time.monotonic() - started:.0f} s)")
        except Exception as error:  # keep the chat alive; never print a stack trace
            print(f"Something went wrong: {type(error).__name__}: {error}")


async def main(url: str) -> None:
    settings = get_settings()
    if not settings.openai_api_key.get_secret_value():
        raise SystemExit(
            "OPENAI_API_KEY is empty: set it in the .env that ENV_FILE_PATH points to."
        )
    if setup_observability(settings, CLIENT_PROJECT):
        print(f"Tracing this chat to the Opik project {CLIENT_PROJECT}.")
    # A server on Azure that was idle has to start first: about 25 s with no answer at all.
    print(f"Connecting to {url}… (a server that was asleep takes up to ~30 s)")
    try:
        async with Client(url) as mcp:
            tools = to_model_tools(await mcp.list_tools())
            initialized = mcp.initialize_result
            instructions = (initialized.instructions if initialized else "") or ""
            system_prompt = f"{instructions}\n\n{CLIENT_RULES}"
            await chat_loop(build_model(settings, tools), mcp, system_prompt)
    finally:
        flush_traces()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://localhost:8000/mcp")
    asyncio.run(main(parser.parse_args().url))
