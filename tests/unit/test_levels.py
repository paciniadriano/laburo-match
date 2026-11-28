"""Certificate -> CEFR, per certificate family. Unknown certificates give None, never a guess."""

import pytest

from src.config.data.levels import certificate_level


@pytest.mark.parametrize(
    ("certificate", "level"),
    [
        ("Cambridge C1 Advanced, 2018", "C1"),
        ("Certificate in Advanced English (CAE)", "C1"),
        ("CAE grade A", "C2"),  # a pass with grade A certifies the level above
        ("B2 First", "B2"),
        ("First Certificate in English: Examen Internacional rendido y aprobado", "B2"),
        ("FCE, grade A", "C1"),
        ("C2 Proficiency", "C2"),
        ("Certificate of Proficiency in English", "C2"),
        ("B1 Preliminary (PET)", "B1"),
        ("A2 Key", "A2"),
        ("Cambridge English Scale 185", "C1"),
    ],
)
def test_cambridge(certificate: str, level: str):
    assert certificate_level(certificate) == level


@pytest.mark.parametrize(
    ("certificate", "level"),
    [
        ("TOEFL iBT 5.5", "C1"),  # the 1-6 scale since 2026: a half band stays in its level
        ("TOEFL iBT 4", "B2"),
        ("TOEFL iBT 6", "C2"),
        ("TOEFL iBT 95/120 (2021)", "C1"),  # 0-120: neither the year nor the maximum is a score
        ("TOEFL iBT 94", "B2"),
        ("TOEFL 114", "C2"),
        ("TOEFL iBT 44", "B1"),
        ("TOEFL", None),  # no score, no level
    ],
)
def test_toefl(certificate: str, level: str | None):
    assert certificate_level(certificate) == level


@pytest.mark.parametrize(
    ("certificate", "level"),
    [
        ("IELTS Academic 8.5", "C2"),
        ("IELTS 7.0", "C1"),
        ("IELTS 6,5", "B2"),  # decimal comma
        ("IELTS General Training 5.5", "B2"),
        ("IELTS 4", "B1"),
        ("IELTS 3.5", None),  # below the levels IELTS maps
        ("IELTS (2019)", None),
    ],
)
def test_ielts(certificate: str, level: str | None):
    assert certificate_level(certificate) == level


@pytest.mark.parametrize(
    ("certificate", "level"),
    [
        ("DELE B2", "B2"),
        ("Diploma de Español DELE C1", "C1"),
        ("DELF B1", "B1"),
        ("DALF C1", "C1"),
        ("DALF", None),  # C1 or C2: the name alone does not say
        ("Goethe-Zertifikat C1", "C1"),
        ("telc Deutsch B2", "B2"),
    ],
)
def test_exams_with_the_level_in_their_name(certificate: str, level: str | None):
    assert certificate_level(certificate) == level


@pytest.mark.parametrize(
    ("certificate", "level"),
    [
        ("CILS DUE", "B2"),
        ("CILS Quattro", "C2"),
        ("CILS A2", "A2"),
        ("CELI 3", "B2"),
        ("CELI Impatto", "A1"),
        ("CELPE-Bras Avançado", "C1"),
        ("Celpe-Bras Intermediário Superior", "B2"),
        ("Celpe-Bras Intermediário", "B1"),
    ],
)
def test_italian_and_portuguese(certificate: str, level: str):
    assert certificate_level(certificate) == level


@pytest.mark.parametrize(
    "certificate",
    [
        "",
        "International English Test",  # unknown exam: the model's reading is used instead
        "Advanced English Certificate, Example Institute",  # not a Cambridge exam
        "Curso de inglés, 7 años",
    ],
)
def test_unknown_certificates_give_no_level(certificate: str):
    assert certificate_level(certificate) is None
