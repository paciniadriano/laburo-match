"""The registry is the one place that knows which sources exist and how each presents itself."""

import pytest

from src.sources import registry
from src.sources.registry import SOURCES, SourceSpec, source_label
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
        live=lambda client: FakeSource([]),
        replay=lambda: FakeSource([]),
    )
    monkeypatch.setitem(registry.SOURCES, "third", spec)

    assert source_label("third") == "Third Portal"
