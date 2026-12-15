"""A `Progress` that records what a tool reported, in order."""


class HeardProgress:
    def __init__(self) -> None:
        self.reports: list[tuple[str, int | None, int | None]] = []

    async def __call__(
        self, message: str, done: int | None = None, total: int | None = None
    ) -> None:
        self.reports.append((message, done, total))

    @property
    def messages(self) -> list[str]:
        return [message for message, _, _ in self.reports]
