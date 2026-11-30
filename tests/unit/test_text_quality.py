"""The CV text check: a few unmapped glyphs are fine, a font of unmapped glyphs is not."""

from src.app.profile.cv.text_quality import MAX_BAD_CHAR_RATIO, assess

# Like a LaTeX CV whose fonts carry no character map for ligatures, dashes and bullets:
# "fi" comes out as (cid:28), "–" as (cid:21), each bullet as (cid:136). Fictional text.
LATEX_LIKE = "\n".join(
    [
        "Senior Software Engineer",
        "Example Systems 2019 (cid:21) Present",
        "(cid:136) Built an e(cid:30)cient pipeline for (cid:28)nancial reports",
        "(cid:136) Led code reviews and mentored three engineers in the team",
        "(cid:136) Designed services in Java and Spring with an Oracle database",
        "(cid:136) Moved the reporting work(cid:29)ows to a cloud data platform",
        "Software Engineering Degree, Example University, 2005 (cid:21) 2011",
    ]
)


def test_each_unmapped_glyph_counts_once():
    quality = assess([LATEX_LIKE])

    assert quality.verdict == "ok"
    # 12 unmapped glyphs in ~400 visible characters: about 3 %, not the 8 characters of
    # "(cid:28)" each, which would make it about 25 %.
    assert quality.bad_char_ratio < MAX_BAD_CHAR_RATIO


def test_a_page_made_of_unmapped_glyphs_is_still_unreadable():
    junk = " ".join(f"(cid:{n})(cid:{n + 1})(cid:{n + 2})" for n in range(3, 300, 3))

    assert assess([junk]).verdict == "unreadable"
