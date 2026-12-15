"""Who pays for the model calls of a request, and the daily limits on it (production only).

The request names its payer once, when the caller is identified; every model call made while
serving it, deep in screening or drafting, adds its cost to that user's counter and to the
server's, through a context variable instead of a parameter threaded through every function.
Tools that spend check both before they start; a call already running may pass a limit by
what it spends, which is accepted. Local mode names no payer, so it records and limits nothing.
"""

from contextvars import ContextVar
from dataclasses import dataclass
from typing import TYPE_CHECKING

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.core import (
    clock,
    usage,  # a module: importing names here would run into `src.llm`'s cycle
)
from src.core.errors import ServicePausedError, UsageLimitError

if TYPE_CHECKING:  # `src.llm` imports this module, through its runner
    from src.llm.backend import Usage

ALL_USERS = "cost:all"
_MICRO = 1_000_000  # counters are integers: costs are kept in microdollars


@dataclass(frozen=True)
class Payer:
    """The user a request spends for, by a key that is not personal data (their trace hash),
    so a counter never names anyone and deleting an account does not reset its day."""

    sessions: async_sessionmaker[AsyncSession]
    user_key: str
    user_daily_usd: float
    daily_ceiling_usd: float

    @property
    def counter(self) -> str:
        return f"cost:{self.user_key}"


_payer: ContextVar[Payer | None] = ContextVar("payer", default=None)


def pay_as(payer: Payer) -> None:
    """Name the payer of the current request. Tasks started after this (a screening round's
    workers) copy the context, so they charge the same user."""
    _payer.set(payer)


def current_payer() -> Payer | None:
    return _payer.get()


async def charge(model: str, tokens: Usage) -> None:
    """Record what one model answer cost, if the request has a payer."""
    payer = _payer.get()
    if payer is None:
        return
    amount = round(usage.cost_usd(model, tokens) * _MICRO)
    if amount > 0:
        await usage.add_usage(
            payer.sessions, (payer.counter, ALL_USERS), usage.utc_day(clock.now()), amount
        )


async def take_daily(kind: str, cap: int) -> bool:
    """Take one of the user's `cap` daily `kind` (searches, CV uploads); False when none is
    left (always True without a payer). Never given back: a search that fails later still
    counts, the safe side."""
    payer = _payer.get()
    if payer is None:
        return True
    day = usage.utc_day(clock.now())
    return await usage.reserve(payer.sessions, f"{kind}:{payer.user_key}", cap, day)


async def ensure_budget() -> None:
    """Refuse a tool that spends once the user's day or the server's day is used up. The
    server's ceiling is checked first: when it is reached no one can spend, whatever is left of
    their own allowance."""
    payer = _payer.get()
    if payer is None:
        return
    day = usage.utc_day(clock.now())
    if await usage.used(payer.sessions, ALL_USERS, day) >= payer.daily_ceiling_usd * _MICRO:
        raise ServicePausedError()
    if await usage.used(payer.sessions, payer.counter, day) >= payer.user_daily_usd * _MICRO:
        raise UsageLimitError()
