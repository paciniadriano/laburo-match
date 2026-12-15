"""The letter as the user sent it: kept word for word when it differs from the system's, read
in its place by every reader of a sent letter, and its sign-off found only next to the user's
signature."""

from typing import Any

from src.app.drafting.letter import letter_text
from src.app.drafting.sent import is_edited, letter_as_sent, sign_off_as_sent, with_sent_letter
from src.models.drafting import DraftContent, Paragraph, Sentence

SYSTEM = DraftContent(
    greeting="Hola equipo de Acme,",
    letter=[Paragraph(sentences=[Sentence(text="Me interesa.", evidence_ids=[], gap="")])],
    sign_off="Saludos,",
    signature="Ana Gómez",
    answers=[],
    summary=[],
)
STORED: dict[str, Any] = {"content": SYSTEM.model_dump(mode="json"), "checklist": ["Apply"]}
EDITED = "Hola equipo de Acme,\n\nMe encantaría sumarme.\n\nUn abrazo,\nAna Gómez"


def test_an_edited_letter_is_kept_word_for_word_next_to_the_draft():
    kept = with_sent_letter(STORED, f"  {EDITED}\n")

    assert kept["sent_letter"] == EDITED
    assert kept["content"] == STORED["content"] and kept["checklist"] == ["Apply"]
    assert letter_as_sent(kept) == EDITED and is_edited(kept)


def test_the_systems_letter_pasted_back_with_other_spacing_is_not_kept():
    pasted = "  ".join(letter_text(SYSTEM).split())  # one line, other spaces

    kept = with_sent_letter({**STORED, "sent_letter": "an earlier paste"}, pasted)

    assert "sent_letter" not in kept  # sent as written: the model's voice, not the user's
    assert letter_as_sent(kept) == letter_text(SYSTEM) and not is_edited(kept)


def test_invisible_characters_are_removed_as_from_a_pasted_posting():
    kept = with_sent_letter(STORED, "Hola​ equipo⁠,\r\nGracias.\u0007")

    assert kept["sent_letter"] == "Hola equipo,\nGracias."


def test_the_sign_off_is_the_short_line_above_the_users_signature():
    assert sign_off_as_sent(with_sent_letter(STORED, EDITED)) == "Un abrazo,"
    assert sign_off_as_sent(STORED) == "Saludos,"  # sent as written: the system's


def test_no_sign_off_is_guessed_when_the_signature_is_not_there_or_a_sentence_is_above_it():
    renamed = EDITED.replace("Ana Gómez", "Ana G.")
    no_sign_off = "Hola,\n\nGracias por leer mi carta y espero noticias pronto.\nAna Gómez"

    assert sign_off_as_sent(with_sent_letter(STORED, renamed)) == ""
    assert sign_off_as_sent(with_sent_letter(STORED, no_sign_off)) == ""
