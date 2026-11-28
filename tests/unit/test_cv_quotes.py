"""A quote is verbatim despite PDF artifacts, and only despite them."""

import pytest

from src.app.profile.quotes import contains_verbatim

CV = (
    "SENIOR QA ANALYST – EXAMPLE MEDIA\n"
    "Coordinación de talleres de intercambio de conocimien-\n"
    "to entre los equipos.\n"
    "Designed e(cid:30)cient pipelines for arti(cid:28)cial intelligence\n"
    "Instituto Tecnol(cid:243)gico de Ejemplo\n"
    "Built a dashboard with the ﬁnance team.\n"
)


@pytest.mark.parametrize(
    "quote",
    [
        "Senior QA Analyst – Example Media",  # case
        "talleres de intercambio de conocimiento entre",  # hyphen and line break inside a word
        "efficient pipelines for artificial intelligence",  # unmapped ffi and fi ligatures
        "Instituto Tecnológico de Ejemplo",  # unmapped accented letter
        "arti(cid:28)cial intelligence",  # the model copied the glyph as it is
        "with the finance team",  # a ligature character in the PDF text
    ],
)
def test_pdf_artifacts_do_not_break_a_real_quote(quote: str):
    assert contains_verbatim(quote, CV)


@pytest.mark.parametrize(
    "quote",
    [
        "Designed scalable pipelines for artificial intelligence",  # paraphrase
        "Senior QA Analyst. Built a dashboard",  # stitched from two places
        "",
    ],
)
def test_anything_else_is_not_verbatim(quote: str):
    assert not contains_verbatim(quote, CV)
