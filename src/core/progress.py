"""Telling the user how far a long tool got, while it works.

Business code receives a `Progress` and calls it at real milestones (a verdict saved, a draft
step starting); it knows nothing of MCP. The router builds one from the request, and a call
that has nobody listening gets `no_progress`. A report must never fail the work it describes.
"""

from typing import Protocol


class Progress(Protocol):
    async def __call__(
        self, message: str, done: int | None = None, total: int | None = None
    ) -> None:
        """`done` of `total` when the work can be counted; a message alone when it cannot, so
        a host never shows a percentage that does not move."""
        ...


async def no_progress(message: str, done: int | None = None, total: int | None = None) -> None:
    return None
