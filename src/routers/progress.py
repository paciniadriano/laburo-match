"""MCP progress notifications for the `Progress` a long tool reports to.

Claude Code shows the message under the running tool, with a percentage when there is a total
(checked on 2026-12-15); a host that sends no progress token gets nothing.
"""

import logging

from fastmcp import Context

from src.core.progress import Progress

logger = logging.getLogger(__name__)


def progress_for(ctx: Context) -> Progress:
    steps = [0]  # MCP wants a value that grows with every notification, even without a count

    async def report(message: str, done: int | None = None, total: int | None = None) -> None:
        steps[0] += 1
        try:
            await ctx.report_progress(done if done is not None else steps[0], total, message)
        except Exception:  # the user's work matters more than its progress line
            logger.warning("progress notification not sent", exc_info=True)

    return report
