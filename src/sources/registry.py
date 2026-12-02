"""The one place that knows which sources exist.

Adding a source means one adapter file that declares its `SPEC`, one line here and its
fixtures: search, screening, listing and the database never name a source.
"""

import logging

from src.config.constants import PASTED_SOURCE, PASTED_SOURCE_LABEL
from src.config.settings import Settings
from src.sources import getonbrd, google_jobs
from src.sources.base import JobSource, SourceContext, SourceSpec

logger = logging.getLogger(__name__)

SOURCES: dict[str, SourceSpec] = {spec.name: spec for spec in (getonbrd.SPEC, google_jobs.SPEC)}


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


def build_sources(context: SourceContext) -> list[JobSource]:
    """Every registered source, live or replaying its fixtures according to `LIVE_SOURCES`."""
    settings = context.settings
    unknown = settings.live_source_names - set(SOURCES)
    if unknown:  # a typo must not silently replay fixtures while the user thinks it is live
        raise ValueError(
            f"LIVE_SOURCES names unknown sources: {', '.join(sorted(unknown))}. "
            f"Known: {', '.join(sorted(SOURCES))}."
        )
    return [
        spec.live(context) if _is_live(spec, settings) else spec.replay()
        for spec in SOURCES.values()
    ]
