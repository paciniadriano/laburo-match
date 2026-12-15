"""What model calls cost, a budget that stops spending when it runs out, and capped resources."""

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core.errors import BudgetExceededError, UnknownModelPriceError
from src.db.models import UsageCounter
from src.llm.backend import Usage

_MILLION = 1_000_000


@dataclass(frozen=True)
class ModelPrice:
    input_per_million: float
    cached_input_per_million: float  # input tokens served from the provider's prompt cache
    output_per_million: float


# Standard rates in USD per million tokens, read on 2026-11-27 from
# https://developers.openai.com/api/docs/pricing and the model page. Prices change: check them
# again before trusting a cost figure, and add a model here before using it in an eval.
PRICES: dict[str, ModelPrice] = {
    "gpt-6-luna": ModelPrice(
        input_per_million=0.10, cached_input_per_million=0.01, output_per_million=0.50
    ),
    # Read on 2026-12-11: the larger model of the letter experiment (phase 7.1).
    "gpt-6.2-sol": ModelPrice(
        input_per_million=2.00, cached_input_per_million=0.10, output_per_million=10.00
    ),
}


def cost_usd(model: str, usage: Usage) -> float:
    """An unknown model is an error, not a free call: a guard that cannot price a call is blind."""
    price = PRICES.get(model)
    if price is None:
        raise UnknownModelPriceError(model)
    uncached = usage.input_tokens - usage.cached_tokens  # `input_tokens` includes the cached ones
    return (
        uncached * price.input_per_million
        + usage.cached_tokens * price.cached_input_per_million
        + usage.output_tokens * price.output_per_million
    ) / _MILLION


class BudgetGuard:
    """Adds up what was spent and refuses new calls once the limit is reached.

    Calls running in parallel when the limit is crossed still finish, so the real total can
    exceed the limit by the cost of a few calls.
    """

    def __init__(self, limit_usd: float) -> None:
        self.limit_usd = limit_usd
        self.spent_usd = 0.0

    def ensure_room(self) -> None:
        if self.spent_usd >= self.limit_usd:
            raise BudgetExceededError(self.limit_usd)

    def charge(self, model: str, usage: Usage) -> float:
        cost = cost_usd(model, usage)
        self.spent_usd += cost
        return cost


def utc_day(now: datetime) -> str:
    """The period name for daily limits: "2026-12-15". They renew at 00:00 UTC, the same moment
    for every user and replica, which the messages state."""
    return now.astimezone(UTC).strftime("%Y-%m-%d")


async def add_usage(
    sessions: async_sessionmaker[AsyncSession], names: tuple[str, ...], period: str, amount: int
) -> None:
    """Add `amount` to each counter, with no cap: spending is recorded after it happened, and
    the limit is checked before the next tool starts (`used`). One transaction for all."""
    async with sessions() as session:
        for name in names:
            statement = insert(UsageCounter).values(name=name, period=period, used=amount)
            await session.execute(
                statement.on_conflict_do_update(
                    index_elements=["name", "period"],
                    set_={"used": UsageCounter.used + amount},
                )
            )
        await session.commit()


async def used(sessions: async_sessionmaker[AsyncSession], name: str, period: str) -> int:
    async with sessions() as session:
        counter = await session.get(UsageCounter, (name, period))
        return counter.used if counter is not None else 0


def calendar_month(now: datetime) -> str:
    """The period name for caps that renew on the first of each month (UTC): "2026-12"."""
    return now.astimezone(UTC).strftime("%Y-%m")


async def reserve(
    sessions: async_sessionmaker[AsyncSession], name: str, cap: int, period: str
) -> bool:
    """Take one unit of `cap` for `name` in `period`, or say there is no room left.

    The caller names the period because providers renew on their own dates (SerpApi on the
    account's sign-up day, so its period is the renewal date); `calendar_month` serves the
    rest. A new period name simply starts a new row from zero.

    One statement does the comparison and the increment, so callers running at the same time
    can never pass the cap (reading the count and then adding to it would let two of them
    both see room for the last unit). It commits in its own session on purpose: the unit is
    spent as soon as the request goes out, even if the caller's transaction rolls back later.
    A unit is never given back, so a failed call still counts: the cap errs on the safe side.
    """
    if cap <= 0:
        return False
    statement = insert(UsageCounter).values(name=name, period=period, used=1)
    statement = statement.on_conflict_do_update(
        index_elements=["name", "period"],
        set_={"used": UsageCounter.used + 1},
        where=UsageCounter.used < cap,
    ).returning(UsageCounter.used)
    async with sessions() as session:
        reserved = (await session.execute(statement)).first() is not None
        await session.commit()
    return reserved
