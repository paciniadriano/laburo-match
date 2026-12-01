"""The registry is the one place that knows which sources exist and how each presents itself."""

import httpx
import pytest
from pydantic import SecretStr

from src.config.settings import Settings
from src.sources import registry
from src.sources.base import JobSource, SourceContext, SourceSpec
from src.sources.getonbrd import GetOnBoardReplay, GetOnBoardSource
from src.sources.google_jobs import GoogleJobsReplay, GoogleJobsSource
from src.sources.registry import SOURCES, build_sources, source_label
from tests.fakes.fake_source import FakeSource


def test_every_registered_source_has_a_label_and_a_matching_name():
    assert "getonbrd" in SOURCES
    for name, spec in SOURCES.items():
        assert spec.name == name and spec.label


def test_labels_come_from_the_registry_and_pasted_jobs_have_their_own():
    assert source_label("getonbrd") == "Get on Board"
    assert source_label("pasted") == "Pasted by you"


def test_a_source_nobody_registered_shows_its_own_name():
    assert source_label("some_new_portal") == "some_new_portal"


def test_a_source_added_only_to_the_registry_is_labelled_everywhere(
    monkeypatch: pytest.MonkeyPatch,
):
    spec = SourceSpec(
        name="third",
        label="Third Portal",
        live=lambda context: FakeSource([]),
        replay=lambda: FakeSource([]),
    )
    monkeypatch.setitem(registry.SOURCES, "third", spec)

    assert source_label("third") == "Third Portal"


def _build(live_sources: str, **settings: str) -> list[JobSource]:
    base = Settings.from_env_file(None).model_copy(update={"live_sources": live_sources})
    base = base.model_copy(update={k: SecretStr(v) for k, v in settings.items()})

    async def no_quota(name: str, cap: int, period: str) -> bool:
        return False

    return list(build_sources(SourceContext(httpx.AsyncClient(), base, no_quota)))


def test_with_no_live_sources_every_source_replays_its_fixtures():
    assert [type(s) for s in _build("")] == [GetOnBoardReplay, GoogleJobsReplay]


def test_a_listed_source_is_live_and_the_list_tolerates_spaces_and_case():
    assert [type(s) for s in _build(" GetOnBrd ,getonbrd")] == [GetOnBoardSource, GoogleJobsReplay]


def test_a_typo_in_live_sources_stops_startup_instead_of_silently_replaying():
    with pytest.raises(ValueError, match="getonboard"):
        _build("getonboard")


def _keyed_spec() -> SourceSpec:
    return SourceSpec(
        name="paid",
        label="Paid Portal",
        live=lambda context: FakeSource([], name="live"),
        replay=lambda: FakeSource([], name="replay"),
        key_setting="serpapi_api_key",
    )


def test_a_source_with_a_key_is_never_live_without_it(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setitem(registry.SOURCES, "paid", _keyed_spec())

    without_key = [s.name for s in _build("paid", serpapi_api_key="")]
    with_key = [s.name for s in _build("paid", serpapi_api_key="k")]
    not_listed = [s.name for s in _build("", serpapi_api_key="k")]

    assert without_key == ["getonbrd", "google_jobs", "replay"]  # no key: replays, spends nothing
    assert with_key == ["getonbrd", "google_jobs", "live"]
    assert not_listed == ["getonbrd", "google_jobs", "replay"]  # a key alone is never enough


def test_google_jobs_spends_searches_only_when_listed_and_given_a_key():
    assert type(_build("google_jobs", serpapi_api_key="")[1]) is GoogleJobsReplay
    assert type(_build("", serpapi_api_key="k")[1]) is GoogleJobsReplay
    live = _build("google_jobs", serpapi_api_key="k")[1]
    assert type(live) is GoogleJobsSource and live.refresh_days == 6
