"""MCP progress: a count when there is one, a growing value when there is not, and a report
that fails never fails the tool."""

from typing import Any, cast

from fastmcp import Context

from src.routers.progress import progress_for


class FakeContext:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.sent: list[tuple[float, float | None, str | None]] = []

    async def report_progress(
        self, progress: float, total: float | None = None, message: str | None = None
    ) -> None:
        if self.fail:
            raise ConnectionError("the host went away")
        self.sent.append((progress, total, message))


async def test_a_count_is_sent_as_is_and_a_message_alone_still_grows():
    ctx = FakeContext()
    report = progress_for(cast(Context, ctx))

    await report("Writing the letter…")
    await report("Fixing what the checks found…")
    await report("Checked 3 of 30 jobs…", 3, 30)

    assert ctx.sent == [
        (1, None, "Writing the letter…"),
        (2, None, "Fixing what the checks found…"),
        (3, 30, "Checked 3 of 30 jobs…"),
    ]


async def test_a_report_that_cannot_be_sent_never_fails_the_tool():
    report = progress_for(cast(Any, FakeContext(fail=True)))

    await report("Checked 1 of 2 jobs…", 1, 2)  # no exception
