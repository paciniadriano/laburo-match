"""The one place that knows which sources exist.

Adding a source means one adapter file, one `SourceSpec` here and its fixtures: search,
screening, listing and the database never name a source. Each spec says how to build the
source for real, how to build its replay of recorded fixtures, and how it is shown to people.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import httpx

from src.config.constants import PASTED_SOURCE, PASTED_SOURCE_LABEL
from src.config.settings import Settings
from src.sources.base import JobSource
from src.sources.getonbrd import GetOnBoardReplay, GetOnBoardSource

logger = logging.getLogger(__name__)

FIXTURES_DIR = Path(__file__).resolve().parents[2] / "fixtures" / "sources"
GETONBRD_RECORDINGS = FIXTURES_DIR / "getonbrd"


def recorded_pages(directory: Path = GETONBRD_RECORDINGS) -> list[Path]:
    """`page-1.json`, `page-2.json`... in page order (numeric, so page 10 comes after page 9)."""
    return sorted(directory.glob("page-*.json"), key=lambda path: int(path.stem.split("-")[1]))


@dataclass(frozen=True)
class SourceSpec:
    name: str  # the value stored in `jobs.source`
    label: str  # how people see it; some sources' terms require showing it as the origin
    live: Callable[[httpx.AsyncClient], JobSource]  # talks to the real API
    replay: Callable[[], JobSource]  # serves recorded fixtures: free, offline, deterministic
    # Name of the `Settings` field holding this source's API key, "" when it needs none. A
    # source with a key is live only when that key is set: it is the one that may cost money.
    key_setting: str = ""


SOURCES: dict[str, SourceSpec] = {
    spec.name: spec
    for spec in [
        SourceSpec(
            name="getonbrd",
            label="Get on Board",
            live=GetOnBoardSource,
            replay=lambda: GetOnBoardReplay(recorded_pages()),
        ),
    ]
}


def source_label(name: str) -> str:
    """The name to show for a `jobs.source` value. A source nobody registered shows its own."""
    if name == PASTED_SOURCE:
        return PASTED_SOURCE_LABEL
    spec = SOURCES.get(name)
    return spec.label if spec else name


def _is_live(spec: SourceSpec, settings: Settings) -> bool:
    """Live only when listed in `LIVE_SOURCES` and, if it needs a key, the key is set."""
    if spec.name not in settings.live_source_names:
        return False
    if not spec.key_setting:
        return True
    if getattr(settings, spec.key_setting).get_secret_value():
        return True
    logger.warning(
        "source listed in LIVE_SOURCES has no key; replaying", extra={"source": spec.name}
    )
    return False


def build_sources(settings: Settings, client: httpx.AsyncClient) -> list[JobSource]:
    """Every registered source, live or replaying its fixtures according to `LIVE_SOURCES`."""
    unknown = settings.live_source_names - set(SOURCES)
    if unknown:  # a typo must not silently replay fixtures while the user thinks it is live
        raise ValueError(
            f"LIVE_SOURCES names unknown sources: {', '.join(sorted(unknown))}. "
            f"Known: {', '.join(sorted(SOURCES))}."
        )
    return [
        spec.live(client) if _is_live(spec, settings) else spec.replay()
        for spec in SOURCES.values()
    ]
