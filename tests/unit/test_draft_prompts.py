"""The draft prompts are built from one copy of each limit, list and checklist."""

from typing import get_args

from src.config.constants import (
    LETTER_MAX_WORDS,
    LETTER_SHORT_MAX_WORDS,
    MAX_CV_SUGGESTIONS,
    MAX_JOB_SENTENCES,
)
from src.config.data.banned_phrases import BANNED_PHRASES
from src.config.data.draft_rubric import DRAFT_RUBRIC
from src.llm.prompts.drafting_common import guidelines
from src.llm.tasks import DRAFT_EDIT, DRAFT_REVIEW, DRAFT_WRITE
from src.models.drafting import RubricRule


def test_the_guidelines_carry_the_limits_the_checks_enforce():
    text = guidelines()

    assert "{" not in text and "}" not in text  # every placeholder filled in
    assert f"at most {LETTER_MAX_WORDS} words ({LETTER_SHORT_MAX_WORDS} when" in text
    assert f"CV suggestions for this job: at most {MAX_CV_SUGGESTIONS}" in text
    assert f"at most {MAX_JOB_SENTENCES} sentences" in text


def test_the_writer_and_the_editor_are_shown_every_banned_phrase():
    for task in (DRAFT_WRITE, DRAFT_EDIT):
        assert all(f'"{phrase}"' in task.system_prompt for phrase in BANNED_PHRASES)


def test_banned_phrases_are_written_as_the_checks_compare_them():
    assert all(phrase == phrase.strip().lower() for phrase in BANNED_PHRASES)
    assert len(set(BANNED_PHRASES)) == len(BANNED_PHRASES)


def test_the_reviewer_answers_exactly_the_checklist_its_output_can_name():
    assert set(get_args(RubricRule)) == set(DRAFT_RUBRIC)
    assert all(f"- {rule}: " in DRAFT_REVIEW.system_prompt for rule in DRAFT_RUBRIC)
