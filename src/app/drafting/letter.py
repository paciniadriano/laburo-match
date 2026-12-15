"""A draft's text as the user reads it, from the sentences the model wrote."""

from src.models.drafting import DraftContent, Sentence


def letter_text(content: DraftContent) -> str:
    """The letter as the user reads it: the greeting on its own, the body's paragraphs, then
    the sign-off with the name on the line under it."""
    body = [sentences_text(paragraph.sentences) for paragraph in content.letter]
    closing = "\n".join(part for part in (content.sign_off, content.signature) if part.strip())
    return "\n\n".join(part.strip() for part in (content.greeting, *body, closing) if part.strip())


def sentences_text(sentences: list[Sentence]) -> str:
    return " ".join(sentence.text for sentence in sentences)
