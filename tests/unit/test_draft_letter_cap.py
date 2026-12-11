"""How long a letter may be: 300 words until the user sends one, then what they send."""

from src.app.drafting.load import letter_cap
from src.config.constants import LETTER_FEEDBACK_MAX_WORDS, LETTER_MAX_WORDS


def test_before_any_letter_is_sent_the_cap_is_the_default():
    assert letter_cap([], from_feedback=False) == LETTER_MAX_WORDS == 300


def test_the_cap_follows_the_median_of_the_letters_sent_plus_a_fifth():
    assert letter_cap([150], from_feedback=False) == 180
    assert letter_cap([120, 150, 400], from_feedback=False) == 180  # one long letter moves nothing
    assert letter_cap([101], from_feedback=False) == 122  # rounded up, never below the median


def test_a_version_written_from_feedback_has_only_the_safety_cap():
    assert letter_cap([], from_feedback=True) == LETTER_FEEDBACK_MAX_WORDS == 500
    assert letter_cap([120], from_feedback=True) == 500


def test_long_letters_sent_never_lift_the_cap_past_the_safety_cap():
    assert letter_cap([450, 480, 490], from_feedback=False) == 500
