"""The one place that knows which sources exist.

Adding a source means one adapter file, one `SourceSpec` here and its fixtures: search,
screening, listing and the database never name a source. Each spec says how to build the
source for real, how to build its replay of recorded fixtures, and how it is shown to people.
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import httpx

from src.config.constants import PASTED_SOURCE, PASTED_SOURCE_LABEL
from src.config.settings import Settings
from src.sources.base import JobSource
from src.sources.getonbrd import GetOnBoardReplay, GetOnBoardSource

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


def build_sources(settings: Settings, client: httpx.AsyncClient) -> list[JobSource]:
    if settings.demo_mode:
        return [spec.replay() for spec in SOURCES.values()]
    return [spec.live(client) for spec in SOURCES.values()]
