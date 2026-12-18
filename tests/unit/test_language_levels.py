import pytest

from src.app.profile.language_levels import cv_writes_level


@pytest.mark.parametrize(
    ("quote", "name", "cefr", "written"),
    [
        ("Inglés: C1", "Inglés", "C1", True),
        ("Español: Nativo", "Español", "C2", True),
        ("Spanish (bilingüe)", "Spanish", "C2", True),
        ("Nativo", "Español", "C2", True),  # one part, under the language's heading
        ("English: Advanced", "English", "C1", False),  # read from a word: to confirm
        ("English: Fluent", "English", "C2", False),
        ("Inglés avanzado, Español nativo", "Inglés", "C2", False),  # Spanish is the native one
        ("Inglés avanzado, Español nativo", "Español", "C2", True),
        ("Inglés C1, Español C2", "Inglés", "C2", False),
        ("English - C1 / Spanish - Native", "Spanish", "C2", True),  # a dash joins, not splits
        ("Inglés: C1. Español: nativo.", "Inglés", "C1", True),
        ("Avanzado, nativo", "Inglés", "C2", False),  # several parts, none names it: ask
        ("Inglés", "Inglés", None, False),
    ],
)
def test_a_level_counts_only_next_to_its_own_language(
    quote: str, name: str, cefr: str | None, written: bool
):
    assert cv_writes_level(quote, name, cefr) is written
