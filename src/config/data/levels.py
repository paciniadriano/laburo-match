"""Language certificates and the CEFR level they certify.

A level read from a certificate is a proposal shown "to confirm", never applied on its own: CVs
write "exam taken" or "course for the CAE", which no table can tell from a pass. A certificate
the table does not know gives None, and the model's own reading of the level is used instead,
also to confirm.

Three kinds of certificate, matched in this order:
1. Scored exams (TOEFL iBT, IELTS, the Cambridge English Scale): the score decides; no score,
   no level.
2. Named exams (Cambridge, CILS, CELI, CELPE-Bras): the exam decides. Passing a Cambridge exam
   with grade A certifies the level above.
3. Exams that write the level in their name (DELE B2, DELF B1, DALF C1, Goethe-Zertifikat C1,
   telc B2): that level.

Sources: TOEFL iBT, ETS, "A banded score scale for the TOEFL iBT test" (April 2026), tables 6
and 7; IELTS, ielts.org "IELTS and the CEFR"; Cambridge, Cambridge English Scale; CILS, CELI and
CELPE-Bras, their issuing universities.
"""

import re
from typing import Literal

from src.core.text import fold

Cefr = Literal["A1", "A2", "B1", "B2", "C1", "C2"]
CEFR_LEVELS: tuple[Cefr, ...] = ("A1", "A2", "B1", "B2", "C1", "C2")

# Score thresholds, highest first: the first threshold a score reaches is its level.
# TOEFL iBT since January 2026: bands 1-6, the same value for every section and the overall.
TOEFL_BANDS: tuple[tuple[float, Cefr], ...] = (
    (6.0, "C2"), (5.0, "C1"), (4.0, "B2"), (3.0, "B1"), (2.0, "A2"), (1.0, "A1"),
)  # fmt: skip
# TOEFL iBT total 0-120, still on certificates taken before 2026 (ETS concordance table).
TOEFL_TOTALS: tuple[tuple[float, Cefr], ...] = (
    (114, "C2"), (95, "C1"), (72, "B2"), (44, "B1"), (24, "A2"),
)  # fmt: skip
# IELTS bands. ielts.org puts the C1 threshold between 6.5 and 7: 7 is the safe reading.
IELTS_BANDS: tuple[tuple[float, Cefr], ...] = (
    (8.5, "C2"), (7.0, "C1"), (5.5, "B2"), (4.0, "B1"),
)  # fmt: skip
CAMBRIDGE_SCALE: tuple[tuple[float, Cefr], ...] = (
    (200, "C2"), (180, "C1"), (160, "B2"), (140, "B1"), (120, "A2"),
)  # fmt: skip

# Cambridge exams by every name CVs use (folded), and the level a pass certifies.
CAMBRIDGE_EXAMS: tuple[tuple[tuple[str, ...], Cefr], ...] = (
    (("c2 proficiency", "certificate of proficiency", "cpe"), "C2"),
    (("c1 advanced", "certificate in advanced english", "cae"), "C1"),
    (("b2 first", "first certificate", "fce"), "B2"),
    (("b1 preliminary", "preliminary english test", "pet"), "B1"),
    (("a2 key", "key english test", "ket"), "A2"),
)
CILS: dict[str, Cefr] = {"uno": "B1", "due": "B2", "tre": "C1", "quattro": "C2"}
CELI: dict[str, Cefr] = {"impatto": "A1", "1": "A2", "2": "B1", "3": "B2", "4": "C1", "5": "C2"}
# Longest names first: "intermediario superior" must not stop at "intermediario".
CELPE_BRAS: tuple[tuple[str, Cefr], ...] = (
    ("intermediario superior", "B2"),
    ("avancado superior", "C2"),
    ("intermediario", "B1"),
    ("avancado", "C1"),
)
# How a CV says a language is the person's own (C2), in English, Spanish and Portuguese, compared
# as whole words with accents folded ("bilingüe" is "bilingue"). Read only in the CV's line for
# that language, never in the whole CV, where "React Native" is a skill.
NATIVE_LEVEL_WORDS = (
    "native",
    "nativo",
    "nativa",
    "bilingual",
    "bilingue",
    "mother tongue",
    "lengua materna",
    "idioma materno",
    "lingua materna",
)

# Exams whose name carries the level ("DELE B2", "Goethe-Zertifikat C1").
LEVEL_IN_NAME = ("dele", "delf", "dalf", "goethe", "telc", "cils", "cambridge")

# A score: up to three digits, maybe one decimal ("7.5", "6,5"). Years have four digits and never
# match; a number after a slash is the scale's maximum ("95/120"), not a score.
_SCORE = re.compile(r"(?<![/\d.,])\b\d{1,3}(?:[.,]\d)?\b")
_LEVEL = re.compile(r"\b([abc][12])\b")
_GRADE_A = re.compile(r"\b(grade|grado|nota|calificacion)\s+a\b")


def certificate_level(certificate: str) -> Cefr | None:
    """The CEFR level a certificate certifies, or None when the table cannot tell.

    `certificate` is free text from a CV, e.g. "Cambridge C1 Advanced, 2018", "IELTS 7.5",
    "First Certificate in English, grade A".
    """
    text = fold(certificate)
    if not text:
        return None
    # Scores come from the original text: folding turns "7.5" into "7 5".
    scores = [float(n.replace(",", ".")) for n in _SCORE.findall(certificate)]
    if level := _scored_level(text, scores):
        return level
    if level := _named_exam_level(text):
        return level
    if any(name in text for name in LEVEL_IN_NAME):
        if found := _LEVEL.search(text):
            return found[1].upper()  # type: ignore[return-value]
    return None


def _scored_level(text: str, scores: list[float]) -> Cefr | None:
    if "toefl" in text:
        bands = [s for s in scores if s <= 6]  # 1-6 since 2026
        totals = [s for s in scores if 6 < s <= 120]  # 0-120 before
        if bands:
            return _threshold(max(bands), TOEFL_BANDS)
        if totals:
            return _threshold(max(totals), TOEFL_TOTALS)
    if "ielts" in text:
        bands = [s for s in scores if s <= 9]
        return _threshold(max(bands), IELTS_BANDS) if bands else None
    if "cambridge" in text:
        scale = [s for s in scores if 120 <= s <= 230]
        if scale:
            return _threshold(max(scale), CAMBRIDGE_SCALE)
    return None


def _named_exam_level(text: str) -> Cefr | None:
    words = set(text.split())
    for names, level in CAMBRIDGE_EXAMS:
        if any((name in words) if " " not in name else (name in text) for name in names):
            return _one_up(level) if _GRADE_A.search(text) else level
    if "cils" in words:
        for word, level in CILS.items():
            if word in words:
                return level
    if "celi" in words:
        for word, level in CELI.items():
            if word in words:
                return level
    if "celpe" in text:
        for name, level in CELPE_BRAS:
            if name in text:
                return level
    return None


def _threshold(score: float, table: tuple[tuple[float, Cefr], ...]) -> Cefr | None:
    return next((level for minimum, level in table if score >= minimum), None)


def _one_up(level: Cefr) -> Cefr:
    return CEFR_LEVELS[min(CEFR_LEVELS.index(level) + 1, len(CEFR_LEVELS) - 1)]
