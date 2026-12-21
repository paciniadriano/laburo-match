"""The review stop: one list of questions, from what the CV says and what is still missing."""

from datetime import date

from src.app.profile import summary
from src.db.models import Evidence
from src.models.cv_profile import CvInferredFields

UNTIL = date(2026, 11, 28)


def _row(label: str, kind: str, name: str, **fields: object) -> Evidence:
    defaults: dict[str, object] = {
        "periods": [],
        "based_on": [],
        "counted_until": None,
        "active": True,
        "strength": "mention",
        "quote": "",
    }
    return Evidence(label=label, kind=kind, name=name, **(defaults | fields))


def _inferred(**fields: object) -> CvInferredFields:
    base: dict[str, object] = {
        "cv_language": "es",
        "suggested_target_roles": ["QA Engineer"],
        "suggested_seniority": "senior",
        "stated_location": "Example City, Argentina",
        "stated_citizenships": [],
        "counted_until": UNTIL,
        "dropped_unverified": 0,
        "dropped_personal": 0,
    }
    return CvInferredFields.model_validate(base | fields)


def _questions(rows: list[Evidence], missing: list[str], **inferred: object) -> list[str]:
    info = _inferred(**inferred)
    experiences = summary.experience_lines(rows, UNTIL)
    languages = summary.language_lines(rows)
    vague = summary.vague_mentions(rows)
    education = summary.education_lines(rows)
    return summary.review_questions(experiences, languages, education, vague, info, missing)


def test_only_ongoing_jobs_still_to_confirm_are_asked_about():
    rows = [
        _row(
            "E1",
            "experience",
            "QA at Example",
            periods=[["2019-07-01", None]],
            counted_until=UNTIL,
        ),
        _row("E2", "experience", "Tester at Sample", periods=[["2015-01-01", "2019-07-01"]]),
        # Confirmed by the user earlier: still going on, never asked again.
        _row("E3", "experience", "Mentor at Sample", periods=[["2021-01-01", None]]),
    ]

    questions = _questions(rows, missing=[], cv_language="")  # only the jobs matter here

    assert questions == [
        "Are you still working as QA at Example? Its time is counted until 2026-11-28."
    ]


def test_a_language_without_a_level_and_the_unlisted_cv_language_are_asked():
    rows = [_row("E3", "language", "Inglés", language="en", cefr=None, level_source=None)]

    questions = _questions(rows, missing=[])

    assert "What is your level of Inglés? (A1 to C2, or native)" in questions
    assert any("written in 'es' but does not list it" in q for q in questions)


def test_a_cv_written_in_a_language_other_than_english_proposes_native():
    questions = _questions([], missing=[], cv_language="pt")

    assert questions == [
        "Your CV is written in 'pt' but does not list it as a language: is it your native "
        "language? If not, what is your level (A1 to C2)?"
    ]


NATIVE_QUESTION = "What is your native language? Your CV does not say."


def test_a_cv_written_in_english_proposes_no_level_and_asks_the_native_language():
    # Many people write their CV in English as a second language: nothing is assumed.
    questions = _questions([], missing=[], cv_language="en")

    assert questions == [
        "Your CV is written in 'en' but does not list it as a language: what is your level? "
        "(A1 to C2, or native)",
        NATIVE_QUESTION,
    ]


def test_english_read_as_c2_from_an_english_cv_does_not_say_which_language_is_native():
    # "English (Fluent)" is often the only language a CV in English lists.
    rows = [
        _row("E3", "language", "English", language="en", cefr="C2", level_source="self_assessed")
    ]

    assert NATIVE_QUESTION in _questions(rows, missing=[], cv_language="en")


def test_another_language_at_native_level_answers_it():
    rows = [
        _row("E3", "language", "English", language="en", cefr="C1", level_source="self_assessed"),
        _row("E4", "language", "Spanish", language="es", cefr="C2", level_source="self_assessed"),
    ]

    assert NATIVE_QUESTION not in _questions(rows, missing=[], cv_language="en")


def test_a_native_language_the_user_confirmed_is_never_asked_again_even_english():
    rows = [
        _row("E3", "language", "English", language="en", cefr="C2", level_source="user_confirmed")
    ]

    assert NATIVE_QUESTION not in _questions(rows, missing=[], cv_language="en")


def test_a_cv_in_another_language_proposes_it_instead_of_asking_the_native_language():
    rows = [
        _row("E3", "language", "Inglés", language="en", cefr="B2", level_source="user_confirmed")
    ]

    assert NATIVE_QUESTION not in _questions(rows, missing=[], cv_language="es")


def test_a_complete_profile_with_confirmed_levels_has_nothing_left_to_ask():
    rows = [
        _row("E4", "language", "Spanish", language="es", cefr="C2", level_source="user_confirmed")
    ]

    assert _questions(rows, missing=[]) == []


def test_missing_fields_are_asked_with_what_the_cv_suggests():
    questions = _questions([], missing=["country", "target_roles", "cv"])

    assert questions[-4:-2] == [
        "Your CV says you live in Example City, Argentina: 'ok' keeps that country, or tell me "
        "which country you live in.",
        "Which roles are you looking for? Separate them with commas, up to 5: each one is "
        "searched on its own, and variants of one role ('Frontend Developer', 'Frontend "
        "Engineer') bring almost the same jobs, so one per kind of work is enough. Not sure "
        "what they are called? Ask me and I suggest some. The CV suggests: QA Engineer.",
    ]


def test_a_country_the_cv_does_not_state_is_asked():
    questions = summary.review_questions(
        [], [], [], [], _inferred(stated_location="", cv_language=""), ["country"]
    )

    assert questions[0] == "Which country do you live in?"


def test_a_level_the_cv_writes_is_never_asked_to_confirm():
    """The person's own word, as a CEFR level or as native, is not asked again after every
    new CV; a level the model read from words and a certificate's level are."""
    rows = [
        _row(
            "E1",
            "language",
            "Spanish",
            language="es",
            cefr="C2",
            level_source="self_assessed",
            quote="Español: Nativo",
        ),
        _row(
            "E2",
            "language",
            "English",
            language="en",
            cefr="C1",
            level_source="self_assessed",
            quote="Inglés: C1",
        ),
        _row(
            "E3",
            "language",
            "Portuguese",
            language="pt",
            cefr="B2",
            level_source="self_assessed",
            quote="Portugués: avanzado",
        ),
        _row(
            "E4",
            "language",
            "Italian",
            language="it",
            cefr="B1",
            level_source="certificate",
            quote="Italiano B1 (CILS UNO)",
        ),
    ]

    lines = {line.name: line.to_confirm for line in summary.language_lines(rows)}
    questions = _questions(rows, missing=[])

    assert lines == {"Spanish": False, "English": False, "Portuguese": True, "Italian": True}
    assert [q for q in questions if q.startswith("Confirm")] == [
        "Confirm your language levels: Portuguese B2 (as the CV describes it), "
        "Italian B1 (from a certificate)."
    ]


def test_setting_up_offers_a_lowest_level_never_proposed_from_the_cv():
    """Optional and never filled from the CV: an "ok" to a CV's "lead" would drop every
    Senior job."""
    questions = _questions([], missing=["country"])

    floor = [q for q in questions if "lowest level" in q]
    assert len(floor) == 1
    assert floor[0].startswith("Optional")
    assert "The CV" not in floor[0]


def test_a_lowest_level_already_set_is_not_offered_again():
    questions = summary.review_questions(
        [], [], [], [], _inferred(), ["country"], has_min_seniority=True
    )

    assert not [q for q in questions if "lowest level" in q]


def test_setting_up_ends_inviting_the_about_me_and_projects_saying_what_they_buy():
    """Only the user can tell them, so the one review stop of the setup invites them, as
    optional, with why: letters in their voice, projects matching and letters can use."""
    last = _questions([], missing=["country"])[-1]

    assert last.startswith("Optional")
    assert "your voice and style" in last
    assert "project you built that your CV does not show" in last
    assert "job matching" in last


def test_with_an_about_me_only_projects_are_invited():
    last = summary.review_questions([], [], [], [], _inferred(), ["country"], has_about=True)[-1]

    assert last.startswith("Optional: any project")
    assert "voice" not in last


def test_a_complete_profile_is_never_invited_again():
    """Asked during setup only: someone who opens their profile later is not nagged."""
    assert not [q for q in _questions([], missing=[]) if q.startswith("Optional")]


def test_with_no_search_yet_skills_shown_in_use_come_first_then_the_ones_used_in_more_places():
    rows = [
        _row("E1", "experience", "QA at Example", periods=[["2021-06-01", "2024-06-01"]]),
        _row("E2", "experience", "Tester at Sample", periods=[["2016-01-01", "2021-06-01"]]),
        _row("E5", "skill", "Jira", strength="mention"),
        _row("E6", "skill", "Playwright", strength="detailed", based_on=["E1"]),
        _row("E7", "skill", "Postman", strength="detailed", based_on=["E1", "E2"]),
        _row("E8", "skill", "Python", strength="weak"),
    ]

    top, names = summary.skill_lines(rows, open_jobs=[])

    assert [line.name for line in top] == ["Postman", "Playwright", "Jira", "Python"]
    assert names == ["Postman", "Playwright", "Jira", "Python"]


def test_the_skills_the_open_jobs_ask_for_most_come_first_with_their_count():
    """What the market rewards tells the user more than alphabetical order; a job counts once
    for a skill however it writes the name ("Type Script" is TypeScript, "python" Python)."""
    rows = [
        _row("E5", "skill", "Jira", strength="detailed", based_on=["E1"]),
        _row("E6", "skill", "Type Script", strength="mention"),
        _row("E7", "skill", "Python", strength="weak"),
    ]

    open_jobs = [{"TypeScript", "React"}] * 9 + [{"python"}] * 3

    top, _ = summary.skill_lines(rows, open_jobs)

    assert [(line.name, line.asked_by_jobs) for line in top] == [
        ("Type Script", 9),
        ("Python", 3),
        ("Jira", 0),
    ]


def test_periods_show_the_last_month_worked_and_whether_a_job_awaits_confirmation():
    rows = [
        _row("E1", "experience", "Dev at Example", periods=[["2019-06-01", "2022-03-01"]]),
        _row(
            "E2",
            "experience",
            "Lead at Sample",
            periods=[["2022-03-01", None]],
            counted_until=date(2026, 3, 1),
        ),
        _row("E3", "experience", "Mentor at Sample", periods=[["2023-01-01", None]]),
    ]

    lines = {line.label: line for line in summary.experience_lines(rows, UNTIL)}

    assert lines["E1"].period == "2019-06 to 2022-02"  # stored end 2022-03-01: Feb was the last
    assert lines["E2"].period == "2022-03 to present (counted until 2026-03-01, to confirm)"
    assert (lines["E2"].years, lines["E2"].counted_until) == (4.0, date(2026, 3, 1))
    assert (lines["E3"].period, lines["E3"].counted_until) == ("2023-01 to present", None)


def test_studies_without_a_known_outcome_are_asked_about_once_in_one_question():
    rows = [
        _row(
            "E1",
            "education",
            "Systems Engineering",
            education_level="bachelor",
            education_status="unknown",
        ),
        _row(
            "E2",
            "education",
            "Professional Music",
            education_level="technical",
            education_status=None,
        ),
        _row(
            "E3",
            "education",
            "High School",
            education_level="secondary",
            education_status="completed",
        ),
    ]

    questions = [q for q in _questions(rows, []) if "studies" in q]

    assert len(questions) == 1
    assert "Systems Engineering" in questions[0] and "Professional Music" in questions[0]
    assert "High School" not in questions[0]


def test_no_studies_question_when_every_outcome_is_known():
    rows = [
        _row(
            "E1",
            "education",
            "Systems Engineering",
            education_level="bachelor",
            education_status="in_progress",
        )
    ]

    assert not [q for q in _questions(rows, []) if "studies" in q]


def test_a_course_is_never_asked_how_it_ended():
    """A course never meets a degree requirement, so its outcome changes nothing."""
    rows = [
        _row(
            "E1",
            "education",
            "Agent Engineering",
            education_level="course",
            education_status="unknown",
        ),
        _row(
            "E2",
            "education",
            "Systems Engineering",
            education_level="bachelor",
            education_status="unknown",
        ),
    ]

    questions = [q for q in _questions(rows, []) if "studies" in q]

    assert len(questions) == 1
    assert "Systems Engineering" in questions[0] and "Agent Engineering" not in questions[0]


def test_missing_office_areas_are_asked_with_the_cv_location():
    question, *_optional = _questions([], missing=["office_areas"], cv_language="")

    assert question.startswith("Where can you go to an office for hybrid or on-site work?")
    assert question.endswith("The CV says: Example City, Argentina.")


def test_only_what_the_cv_calls_basic_is_asked_and_never_after_the_user_answered():
    rows = [
        _row("E4", "skill", "Docker", strength="weak", source="cv", normalized_name="docker"),
        _row("E5", "skill", "Kafka", strength="weak", source="cv", normalized_name="kafka"),
        # The user's own answers: "Docker: basic" and a weak skill they added.
        _row("E9", "skill", "Docker", strength="weak", source="user", normalized_name="docker"),
        _row("E10", "skill", "Rust", strength="weak", source="user", normalized_name="rust"),
    ]

    assert [vague.name for vague in summary.vague_mentions(rows)] == ["Kafka"]


def test_a_skill_read_from_the_cv_and_told_by_the_user_is_one_line():
    rows = [
        _row("E11", "skill", "Angular", strength="mention", source="cv"),
        _row("E73", "skill", "Angular", strength="detailed", based_on=["E1"], source="user"),
        _row("E9", "skill", "ASP .NET", strength="detailed", based_on=["E1"], source="cv"),
        _row("E71", "skill", "ASP.NET", strength="detailed", based_on=["E1"], source="user"),
    ]

    top, names = summary.skill_lines(rows, open_jobs=[])

    assert [(line.label, line.name) for line in top] == [("E9", "ASP .NET"), ("E73", "Angular")]
    assert names == ["ASP .NET", "Angular"]


def test_a_job_counts_for_a_skill_however_either_writes_its_name():
    rows = [
        _row("E54", "skill", "ReAct agent pattern", strength="detailed"),
        _row("E65", "skill", "ReactJS", strength="detailed"),
    ]

    top, names = summary.skill_lines(rows, open_jobs=[{"React"}, {"React.js", "Redux"}])

    assert [(line.name, line.asked_by_jobs) for line in top] == [
        ("ReactJS", 2),
        ("ReAct agent pattern", 0),
    ]
    assert names == ["ReactJS", "ReAct agent pattern"]


def test_every_skill_name_goes_with_the_first_few():
    """Before any search, a skill used at one job sorts below the skills of three; a host read
    the first ones as every skill and said React was missing from the CV (2026-12-18)."""
    rows = [
        _row(f"E{n}", "skill", f"Skill {n}", strength="detailed", based_on=["E1", "E2", "E3"])
        for n in range(10, 10 + summary.MAX_TOP_SKILLS)
    ] + [_row("E99", "skill", "React", strength="detailed", based_on=["E1"])]

    top, names = summary.skill_lines(rows, open_jobs=[])

    assert "React" not in [line.name for line in top]
    assert names[-1] == "React" and len(names) == summary.MAX_TOP_SKILLS + 1


def test_certifications_and_other_items_are_listed_apart_from_studies():
    # Found in the C4 session: a certification read from the CV was stored, but no list showed
    # it, so the user believed the CV reading had missed it.
    rows = [
        _row("E1", "education", "BSc Computer Science"),
        _row("E2", "certification", "Professional Certification in Deep Learning"),
        _row("E3", "other", "Mentored 3 junior developers"),
    ]

    assert [line.name for line in summary.certification_lines(rows)] == [
        "Professional Certification in Deep Learning"
    ]
    assert [line.name for line in summary.education_lines(rows)] == ["BSc Computer Science"]
    assert [line.name for line in summary.other_lines(rows)] == ["Mentored 3 junior developers"]


def test_each_item_lists_the_skills_used_there_one_name_per_skill():
    rows = [
        _row("E1", "experience", "Developer at Example", periods=[["2020-01-01", "2024-01-01"]]),
        _row("E2", "experience", "Intern at Sample", periods=[["2018-01-01", "2019-01-01"]]),
        _row("E3", "project", "Side project"),
        _row("E4", "education", "BSc Computer Science", education_level="bachelor"),
        _row("E5", "skill", "TypeScript", strength="detailed", based_on=["E1"]),
        _row("E6", "skill", "React", strength="detailed", based_on=["E1", "E3"]),
        # The same skill told by the user, resting on another job: one name, both places.
        _row("E7", "skill", "ReactJS", strength="detailed", based_on=["E2"], source="user"),
        _row("E8", "skill", "algorithms", strength="detailed", based_on=["E4"]),
        _row("E9", "skill", "Kubernetes"),  # only listed: used nowhere
    ]
    jobs = {line.label: line.skills for line in summary.experience_lines(rows, UNTIL)}
    assert jobs == {"E1": ["React", "TypeScript"], "E2": ["React"]}
    assert [line.skills for line in summary.project_lines(rows)] == [["React"]]
    assert [line.skills for line in summary.education_lines(rows)] == [["algorithms"]]


def test_a_confirmed_level_a_new_cv_also_writes_is_shown_once():
    rows = [
        _row(
            "E26",
            "language",
            "Spanish",
            language="es",
            cefr="C2",
            level_source="user_confirmed",
            source="user",
        ),
        _row(
            "E150",
            "language",
            "Spanish",
            language="es",
            cefr="C2",
            level_source="self_assessed",
            quote="Spanish: Native",
        ),
        _row(
            "E151",
            "language",
            "English",
            language="en",
            cefr="C1",
            level_source="self_assessed",
            quote="English: C1 (Advanced)",
        ),
    ]

    assert [(line.label, line.name) for line in summary.language_lines(rows)] == [
        ("E26", "Spanish"),
        ("E151", "English"),
    ]
