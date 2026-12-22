"""The draft's deterministic checks: what each rule catches, and the good sentences it must not
catch, since a false alarm costs an edit round and, at the end, a deleted sentence."""

from datetime import date
from typing import Any

import pytest

from src.app.drafting.checks import _mentions, check_draft, language_of
from src.app.drafting.inputs import draft_context
from src.config.constants import LETTER_MAX_WORDS
from src.db.models import Evidence, Job
from src.models.drafting import Answer, DraftContent, Paragraph, Sentence
from src.models.matching import RequirementLevel
from src.models.profile import WritingStyle
from tests.factories import make_requirement

TODAY = date(2026, 12, 8)
CV = (
    "Frontend Engineer at Nimbus, 2022 - present\n"
    "Built the checkout used by 10,000 merchants in React\n"
    "Skills: React, Docker (basic), front-end development"
)
POSTING = Job(
    title="Frontend Developer",
    company="Acme",
    language="en",
    raw_text="Acme builds logistics software for 50 countries. We use React, Go and Kubernetes.",
)


def _item(label: str, kind: str, name: str, **columns: Any) -> Evidence:
    fields: dict[str, Any] = {"strength": "detailed", "periods": [], "based_on": [], "quote": ""}
    fields |= {"source": "cv", "active": True} | columns
    return Evidence(label=label, kind=kind, name=name, **fields)


EVIDENCE = [
    _item(
        "E1",
        "experience",
        "Frontend Engineer at Nimbus",
        periods=[["2022-01-01", "2026-12-01"]],  # 4.9 years
        quote="Built the checkout used by 10,000 merchants in React",
    ),
    _item("E2", "skill", "React", based_on=["E1"], quote="React"),
    _item("E3", "skill", "Docker", strength="weak", quote="Docker (basic)"),
    _item("E4", "skill", "Spring Boot", source="user", quote="used it at Nimbus"),
]
CONTEXT = draft_context(
    POSTING,
    [
        make_requirement(text="React", min_years=3),
        make_requirement(text="Go"),
        make_requirement(text="Kubernetes"),
    ],
    [["React"], ["Go"], ["Kubernetes"]],
    [
        RequirementLevel(level="met", reason="", years=4.9, evidence=["E1", "E2"]),
        RequirementLevel(level="missing", reason="", missing=["Go"]),
        RequirementLevel(level="missing", reason="", missing=["Kubernetes"], related=["E3"]),
    ],
    EVIDENCE,
    WritingStyle(),
    CV,
    "en",
    TODAY,
)


def _s(text: str, *ids: str, gap: str = "") -> Sentence:
    return Sentence(text=text, evidence_ids=list(ids), gap=gap)


def _draft(*sentences: Sentence, **parts: Any) -> DraftContent:
    letter = [Paragraph(sentences=list(sentences))] if sentences else []
    return DraftContent(
        greeting="",
        sign_off="",
        signature="",
        letter=letter,
        answers=parts.get("answers", []),
        summary=[],
    )


def _rules(draft: DraftContent, style: WritingStyle | None = None) -> set[str]:
    return {failure.rule for failure in check_draft(draft, CONTEXT, style or WritingStyle())}


def _sentence_rules(sentence: Sentence) -> set[str]:
    return _rules(_draft(sentence))


# --- what must pass ---------------------------------------------------------------------------


def test_a_sentence_true_to_what_it_cites_passes():
    assert (
        _sentence_rules(_s("At Nimbus I built the checkout 10,000 merchants use.", "E1")) == set()
    )
    assert (
        _sentence_rules(_s("Since 2022 I have built front-end features in React.", "E1", "E2"))
        == set()
    )
    assert (
        _sentence_rules(_s("I have more than 4 years of experience building in React.", "E1", "E2"))
        == set()
    )


def test_a_gap_argued_honestly_passes():
    sentence = _s(
        "I have not used Kubernetes in production, but I have deployed apps with Docker.",
        "E3",
        gap="Kubernetes",
    )
    assert _sentence_rules(sentence) == set()


def test_sentences_about_the_job_pass_without_evidence():
    assert (
        _sentence_rules(_s("I like that Acme ships logistics software to 50 countries.")) == set()
    )
    assert _sentence_rules(_s("Me atrae que el equipo trabaje con React.")) == set()


def test_placeholders_are_the_users_to_write():
    answer = Answer(
        question="Do you need visa sponsorship?",
        sentences=[_s("[To fill in: whether you need visa sponsorship and your salary in USD]")],
    )
    assert _rules(_draft(answers=[answer])) == set()


def test_words_that_only_look_like_a_rule_pass():
    # "go live" is not the Go language; a technical "proactive" is not the banned phrase.
    assert _sentence_rules(_s("I helped the checkout go live in React.", "E1")) == set()
    assert (
        _sentence_rules(_s("Implementé monitoreo proactivo del checkout en React.", "E1")) == set()
    )


# --- what must fail ---------------------------------------------------------------------------


# Two jobs and React used at both, as in the sample profile: React counted 7.9 years by the
# matching (the card's number), more than either job alone.
TWO_JOBS = [
    _item(
        "E1",
        "experience",
        "Frontend Engineer at Nimbus",
        periods=[["2022-01-01", "2026-12-01"]],  # 4.9 years
        quote="Built the checkout used by 10,000 merchants",
    ),
    _item(
        "E5",
        "experience",
        "Frontend Developer at Pampa",
        periods=[["2019-01-01", "2022-01-01"]],  # 3.0 years
        quote="onboarding and payment flows",
    ),
    _item("E2", "skill", "React", based_on=["E1", "E5"], quote="React"),
    _item("E6", "skill", "ASP.NET MVC", based_on=["E1"], quote="ASP.NET MVC"),
]
TWO_JOBS_CONTEXT = draft_context(
    Job(title="Front-End Engineer", company="Lumen", language="en", raw_text="React, React Native"),
    [
        make_requirement(text="5+ years of React", min_years=5),
        make_requirement(text="React Native"),
    ],
    [["React"], ["React Native"]],
    [
        RequirementLevel(level="met", reason="", years=7.95, evidence=["E1", "E5"]),
        RequirementLevel(level="missing", reason="", missing=["React Native"]),
    ],
    TWO_JOBS,
    WritingStyle(),
    "Built the checkout used by 10,000 merchants\nonboarding and payment flows\nReact, ASP.NET MVC",
    "en",
    TODAY,
)
YEARS_OF_REACT = "How many years of professional experience do you have with React?"


def _answer_rules(question: str, *sentences: Sentence) -> set[str]:
    draft = _draft(answers=[Answer(question=question, sentences=list(sentences))])
    return {f.rule for f in check_draft(draft, TWO_JOBS_CONTEXT, WritingStyle())}


def _two_jobs_rules(sentence: Sentence) -> set[str]:
    return {f.rule for f in check_draft(_draft(sentence), TWO_JOBS_CONTEXT, WritingStyle())}


def test_years_of_what_the_job_asks_are_never_more_than_its_count():
    assert "years_overstated" in _sentence_rules(_s("I have almost 5 years of React.", "E1"))
    # The count is the card's, whichever items the sentence cites.
    assert "years_overstated" not in _sentence_rules(_s("I bring 3 years of React.", "E2"))


def test_years_of_react_over_two_jobs_pass_as_the_card_counts_them():
    # Found by the drafts eval: "More than 7 years" (Nimbus + Pampa) failed against the
    # longest job alone (4.9), and the net left the answer as a placeholder.
    assert _answer_rules(YEARS_OF_REACT, _s("More than 7 years.", "E1", "E5")) == set()
    assert "years_overstated" in _answer_rules(YEARS_OF_REACT, _s("More than 8 years.", "E1"))


def test_years_of_a_skill_never_pass_the_jobs_it_was_used_at():
    # Found by the second drafts eval: "web applications with React" was counted over every web
    # job (10.7 years) and "more than 10 years ... with React" passed; React was used at two.
    inflated = draft_context(
        Job(title="Front-End Engineer", company="Lumen", language="en", raw_text="React"),
        [make_requirement(text="5+ years building web applications with React", min_years=5)],
        [["web application development with React"]],
        [RequirementLevel(level="met", reason="", years=10.7, evidence=["E1", "E5"])],
        [
            *TWO_JOBS,
            _item("E7", "experience", "Junior at Delta", periods=[["2016-01-01", "2019-01-01"]]),
        ],
        WritingStyle(),
        "Built the checkout used by 10,000 merchants",
        "en",
        TODAY,
    )
    draft = _draft(
        answers=[
            Answer(question=YEARS_OF_REACT, sentences=[_s("More than 10 years.", "E1", "E5", "E7")])
        ]
    )
    failure = next(
        f for f in check_draft(draft, inflated, WritingStyle()) if f.rule == "years_overstated"
    )
    assert "React was used at jobs adding up to 7.9" in failure.problem
    seven = _draft(
        answers=[Answer(question=YEARS_OF_REACT, sentences=[_s("More than 7 years.", "E1", "E5")])]
    )
    assert check_draft(seven, inflated, WritingStyle()) == []


def test_years_of_a_skill_no_requirement_counts_are_never_stated():
    # The phase 5 false fact: a skill listed under a long job is not that job's years.
    sentence = _s("I have more than 4 years of ASP.NET MVC.", "E1", "E6")
    assert "years_overstated" in _two_jobs_rules(sentence)


def test_years_of_experience_in_general_go_up_to_every_job_together():
    # The introduction states the total INTRODUCTION gives (7.9 here: 2019 to 2026) while it
    # cites only the main job, so the cited jobs alone cannot be the limit.
    general = "I have more than 7 years of experience building web products."
    assert _two_jobs_rules(_s(general, "E1", "E5")) == set()
    assert _two_jobs_rules(_s(general, "E1")) == set()
    assert TWO_JOBS_CONTEXT.total_years == 7.9
    eight = "I have more than 8 years of experience building web products."
    assert "years_overstated" in _two_jobs_rules(_s(eight, "E1", "E5"))


def _years_problem(sentence: Sentence, context: Any = TWO_JOBS_CONTEXT) -> str:
    failures = check_draft(_draft(sentence), context, WritingStyle())
    return next(f.problem for f in failures if f.rule == "years_overstated")


def test_a_career_figure_next_to_a_name_is_moved_to_its_own_sentence_not_cut():
    # Found on Azure (2026-12-18): "18 years of experience, most recently at Publicis, where I
    # worked on a media optimization platform" failed as 18 years of the skill "Media
    # optimization"; told to leave the years out, the editor cut them and left "I'm a software
    # engineer, most recently as a…". A figure up to the career's total may be that total.
    problem = _years_problem(
        _s("I have more than 7 years of experience, lately building ASP.NET MVC apps.", "E1", "E6")
    )
    assert "no years are counted for ASP.NET MVC" in problem
    assert "in a sentence of its own that does not name ASP.NET MVC" in problem
    assert problem.endswith("otherwise leave the years out.")


def test_a_career_figure_next_to_what_the_job_counts_is_never_lowered_to_that_count():
    # Told only "the job's count for React is 3.0", the editor could write "more than 3 years of
    # experience": no lie, but 4.9 years of career gone from the introduction.
    react_at_pampa = draft_context(
        Job(title="Front-End Engineer", company="Lumen", language="en", raw_text="React"),
        [make_requirement(text="3+ years of React", min_years=3)],
        [["React"]],
        [RequirementLevel(level="met", reason="", years=3.0, evidence=["E5"])],
        TWO_JOBS,
        WritingStyle(),
        "Built the checkout used by 10,000 merchants\nonboarding and payment flows\nReact",
        "en",
        TODAY,
    )
    sentence = _s("I have more than 7 years of experience, lately with React at Nimbus.", "E1")
    problem = _years_problem(sentence, react_at_pampa)
    assert "the job's count for React is 3.0" in problem
    assert "in a sentence of its own that does not name React" in problem
    assert problem.endswith("otherwise state at most 3.0.")


def test_a_figure_above_the_career_is_never_offered_its_own_sentence():
    problem = _years_problem(_s("I have more than 9 years of ASP.NET MVC.", "E1", "E6"))
    assert (
        problem == "States 9 years, but no years are counted for ASP.NET MVC; leave the years out."
    )
    # Nothing named: the limit is the career itself, so there is nothing to move.
    general = _years_problem(
        _s("I have more than 8 years of experience building web products.", "E1")
    )
    assert "of its own" not in general


def test_years_of_experience_in_general_are_said_once():
    intro = _s("I have been a front-end developer for more than 7 years.", "E1")
    again = _s("Those 7 years taught me to ship small changes.", "E1")
    draft = _draft(intro, again)
    failures = [f for f in check_draft(draft, TWO_JOBS_CONTEXT, WritingStyle())]
    twice = [f for f in failures if f.rule == "years_twice"]
    assert [(f.place.index, f.place.sentence) for f in twice] == [(1, 2)]
    assert "letter paragraph 1, sentence 1 already did" in twice[0].problem
    assert not any(f.truthfulness for f in twice)  # the editor fixes it; the net never deletes it
    # A figure about a technology is another fact: "4 years at Nimbus" and "4 years of React".
    react = _s("I have used React for more than 4 years.", "E1", "E2")
    nimbus = _s("I spent more than 4 years at Nimbus.", "E1")
    rules = {f.rule for f in check_draft(_draft(react, nimbus), TWO_JOBS_CONTEXT, WritingStyle())}
    assert "years_twice" not in rules


def test_a_name_inside_a_longer_one_the_job_asks_is_not_named():
    # Found by the drafts eval: an answer was deleted for naming the candidate's React.
    keen = _s("I would like to ship a React Native app to both stores.")
    assert _answer_rules("Have you shipped a React Native app?", keen) == set()
    # A bare "No" is a lack with no bridge: the answer becomes the user's to write.
    no = _s("No, I have not shipped a React Native app to either store.")
    assert _answer_rules("Have you shipped a React Native app?", no) == {"lack_without_bridge"}
    # React named on its own as well still counts as named.
    assert _mentions("React and React Native", ["React", "React Native"]) == [
        "React",
        "React Native",
    ]
    assert _mentions("React Native apps", ["React", "React Native"]) == ["React Native"]


def test_a_technology_in_the_jobs_title_is_the_jobs():
    # Found by the second drafts eval: the plain opening naming "Engineer (React)" was deleted.
    titled = draft_context(
        Job(
            title="Senior Front-End Engineer (React)", company="Lumen", language="en", raw_text="x"
        ),
        [make_requirement(text="TypeScript")],
        [["TypeScript"]],
        [RequirementLevel(level="met", reason="", evidence=["E1"])],
        TWO_JOBS,
        WritingStyle(),
        "x",
        "en",
        TODAY,
    )
    opening = _s("I read your posting for the Senior Front-End Engineer (React) role.")
    assert check_draft(_draft(opening), titled, WritingStyle()) == []
    assert check_draft(_draft(_s("I know React well.")), titled, WritingStyle()) != []


def test_citing_a_job_supports_the_skills_the_profile_says_were_used_there():
    # Found by the drafts eval: "at Pampa … with React" was deleted though React rests on Pampa.
    assert _two_jobs_rules(_s("At Pampa I built onboarding and payment flows in React.", "E5")) == (
        set()
    )
    assert "unsupported_name" in _two_jobs_rules(
        _s("At Pampa I built payment flows in ASP.NET MVC.", "E5")
    )


def test_the_message_names_the_items_that_hold_a_name_the_sentence_cannot_support():
    # The editor cites the right item instead of guessing, or deleting a true sentence.
    [failure] = check_draft(
        _draft(_s("At Nimbus I built the checkout in React.", "E4")), CONTEXT, WritingStyle()
    )
    assert failure.rule == "unsupported_name"
    assert failure.problem.endswith("React is in E1, E2: cite it, or drop the name.")
    [failure] = check_draft(
        _draft(_s("I built the checkout with Docker in Go.", "E1")), CONTEXT, WritingStyle()
    )
    assert failure.problem.endswith(
        "No item names Go: drop it. Docker is in E3: cite it, or drop the name."
    )


def test_a_gap_sentence_may_write_the_numbers_the_jobs_gaps_carry():
    context = draft_context(
        POSTING,
        [make_requirement(text="Advanced Java 8 or later")],
        [["Java"]],
        [RequirementLevel(level="missing", reason="", missing=["Java"])],
        EVIDENCE,
        WritingStyle(),
        CV,
        "en",
        TODAY,
    )
    gap = _draft(
        _s("I have not worked with Java 8, but I built the checkout in React.", "E1", gap="Java")
    )
    claim = _draft(_s("I worked with Java 8.", "E1"))

    assert check_draft(gap, context, WritingStyle()) == []
    assert "number_not_in_evidence" in {f.rule for f in check_draft(claim, context, WritingStyle())}


def test_the_greeting_sign_off_and_signature_are_checked_as_lines_that_cite_nothing():
    framed = _draft(_s("I built the checkout in React.", "E1"))
    good = framed.model_copy(
        update={"greeting": "Hello Acme team,", "sign_off": "Thanks,", "signature": "[Your name]"}
    )
    copied = framed.model_copy(update={"greeting": "Hi Tallo team,", "signature": "Ana Paz"})

    assert _rules(good) == set()
    found = check_draft(copied, CONTEXT, WritingStyle())
    assert [(f.rule, str(f.place)) for f in found] == [
        ("unknown_name", "the greeting"),
        ("unknown_name", "the signature"),  # a name neither the CV nor the style writes
    ]


def test_a_name_or_number_the_cited_items_do_not_state_fails():
    assert "unsupported_name" in _sentence_rules(_s("I built the checkout with Docker.", "E1"))
    assert "number_not_in_evidence" in _sentence_rules(
        _s("I built the checkout 20,000 merchants use.", "E1")
    )
    assert "unknown_name" in _sentence_rules(_s("At Google I built the checkout in React.", "E1"))
    assert "unknown_evidence" in _sentence_rules(_s("I built the checkout in React.", "E9"))


def test_a_gap_label_must_be_one_of_the_jobs_and_only_a_real_one_names_without_evidence():
    # A wrong label is fixed by the editor and never deletes the sentence; it lists the right
    # ones, so the editor can fix it.
    failures = check_draft(
        _draft(_s("I have not used Python, but I know React.", "E2", gap="Python")),
        CONTEXT,
        WritingStyle(),
    )
    failure = next(f for f in failures if f.rule == "gap_unknown")
    assert not failure.truthfulness
    assert '"Kubernetes"' in failure.problem
    # Naming the job's Kubernetes without citing it is allowed only under its own gap label.
    wrong_label = _s("I have not used Kubernetes, but I run Docker.", "E3", gap="Containers")
    assert _sentence_rules(wrong_label) == {"gap_unknown", "unsupported_name"}


def test_pay_authorization_and_location_are_never_stated():
    assert "salary_mentioned" in _sentence_rules(_s("My salary expectation is flexible."))
    assert "salary_mentioned" in _sentence_rules(_s("I would expect USD 4000 a month."))
    assert "authorization_or_location" in _sentence_rules(_s("I am authorized to work in Chile."))
    assert "authorization_or_location" in _sentence_rules(_s("No necesito patrocinio de visa."))


def test_banned_phrases_and_the_users_own_are_caught():
    assert "banned_phrase" in _sentence_rules(_s("I am a team player."))
    style = WritingStyle(phrases_to_avoid=["cutting edge"])
    assert "banned_phrase" in _rules(_draft(_s("I like cutting-edge tools.")), style)


def test_a_sentence_without_evidence_never_names_the_candidates_skills():
    assert "uncited_names_evidence" in _sentence_rules(_s("I know Spring Boot well."))


def test_only_two_sentences_without_evidence_may_talk_about_the_jobs_stack():
    failures = check_draft(
        _draft(_s("You use React."), _s("You also use Kubernetes."), _s("And React again.")),
        CONTEXT,
        WritingStyle(),
    )

    assert [(f.rule, f.place.sentence) for f in failures] == [("too_many_job_sentences", 3)]


# --- form -------------------------------------------------------------------------------------


def test_length_and_language():
    # The cap is the context's, the number the writer was shown in STYLE.
    assert "letter_too_long" in _rules(_draft(_s("React " * (LETTER_MAX_WORDS + 1))))
    assert "letter_too_long" not in _rules(_draft(_s("React " * LETTER_MAX_WORDS)))
    spanish = _draft(_s("Me gusta el producto y los desafíos con mi equipo en la empresa."))
    assert "wrong_language" in _rules(spanish)  # the posting is in English


def test_the_language_is_told_only_when_the_text_says_it_clearly():
    assert language_of("Hello,") == ""
    assert language_of("I built the checkout and the API for my team at Nimbus") == "en"
    assert language_of("Construí el checkout y los pagos con mi equipo en Nimbus") == "es"
    assert language_of("Construí o checkout e os pagamentos com meu time em Nimbus") == "pt"


def test_a_sentence_that_tells_a_proof_again_fails_as_form():
    proof = _s("At Nimbus I built the checkout used by 10,000 merchants in React.", "E1")
    retold = _s(
        "I have not used Kubernetes, but I built the checkout used by 10,000 merchants.",
        "E1",
        gap="Kubernetes",
    )
    again = _s("I built the checkout used by 10,000 merchants.", "E1")  # not a gap sentence

    [failure] = [f for f in check_draft(_draft(proof, retold), CONTEXT, WritingStyle())]

    assert failure.rule == "retells" and not failure.truthfulness  # never deleted
    assert str(failure.place) == "letter paragraph 1, sentence 2"
    assert '"i built the checkout used"' in failure.problem
    assert "letter paragraph 1, sentence 1" in failure.problem
    assert "retells" in _rules(_draft(proof, again))  # anywhere in the letter


def test_pointing_back_or_a_shared_opening_pass():
    proof = _s("At Nimbus I built the checkout used by 10,000 merchants in React.", "E1")
    back = _s(
        "I have not used Kubernetes, but that checkout ran on Docker.", "E1", gap="Kubernetes"
    )
    opening = _s("At Nimbus I built the checkout in React.", "E1")  # 4 shared words, then facts

    assert "retells" not in _rules(_draft(proof, back))
    assert "retells" not in _rules(_draft(opening, back))


# --- what the candidate lacks -------------------------------------------------------------------


def test_a_lack_is_said_only_in_the_gap_sentence_next_to_the_experience_it_cites():
    bridged = _s(
        "I have not used Kubernetes, but I shipped the checkout with Docker.",
        "E1",
        gap="Kubernetes",
    )
    bare = _s("I have not used Kubernetes.", gap="Kubernetes")
    elsewhere = _s("I have not worked with Go, but I learn fast.")
    spanish = _s("No he trabajado con Go.")

    assert not _sentence_rules(bridged) & {"lack_without_bridge", "self_doubt"}
    for sentence in (bare, elsewhere, spanish):
        [failure] = [
            f
            for f in check_draft(_draft(sentence), CONTEXT, WritingStyle())
            if f.rule == "lack_without_bridge"
        ]
        assert failure.truthfulness  # deleted when it remains


@pytest.mark.parametrize(
    "text",
    [
        "I have not yet demonstrated that I understand the code I ship.",
        "I am not sure I can lead the migration.",
        "No estoy seguro de poder liderar la migración.",
        "No sé si tengo el nivel que buscan.",
        "Não tenho certeza se atendo ao requisito.",
    ],
)
def test_a_doubt_about_the_candidate_is_never_written_whatever_it_cites(text: str):
    assert "self_doubt" in _sentence_rules(_s(text, "E1", gap="Kubernetes"))


@pytest.mark.parametrize(
    "text",
    [
        "No tengo dudas de que vamos a llegar a buen puerto.",
        "I have no doubt the team will ship it.",
        "I have not stopped learning since then.",
        "Nunca dejé de aprender.",
        "I have never had a production outage on my watch.",
        "Your product is not yet launched in Brazil.",
        "No dudo que el equipo va a crecer.",
        "Make sure the checkout works.",
    ],
)
def test_sentences_that_lack_or_doubt_nothing_pass(text: str):
    assert not _sentence_rules(_s(text)) & {"lack_without_bridge", "self_doubt"}


# --- links -------------------------------------------------------------------------------------


def _link_rules(sentence: Sentence, given: str = "") -> set[str]:
    return {f.rule for f in check_draft(_draft(sentence), CONTEXT, WritingStyle(), given)}


def test_a_link_the_user_gave_passes_and_its_words_are_not_names_or_numbers():
    # Read as words, the path would name Docker (not in E1), "CheckoutDemo" (in nothing) and
    # 2024 (a number E1 does not state): three truthfulness failures for the user's own link.
    link = "https://github.com/martina/docker-CheckoutDemo-2024"
    sentence = _s(f"At Nimbus I built the checkout, and the demo is at {link}.", "E1")

    assert _link_rules(sentence, given=f"add my demo: {link}") == set()


@pytest.mark.parametrize(
    "written",
    [
        "github.com/martina/demo",
        "https://www.GitHub.com/martina/demo/",
        "www.github.com/martina/demo",
    ],
)
def test_a_given_link_matches_with_or_without_scheme_www_case_or_final_slash(written: str):
    sentence = _s(f"The demo is at {written}.")

    assert _link_rules(sentence, given="https://github.com/martina/demo") == set()


def test_a_link_nobody_gave_is_a_truthfulness_failure_that_names_it_as_written():
    sentence = _s("My portfolio is at https://martina.dev/Portfolio.", "E1")

    [failure] = check_draft(_draft(sentence), CONTEXT, WritingStyle())

    assert failure.rule == "invented_link" and failure.truthfulness
    assert "https://martina.dev/Portfolio," in failure.problem  # as written, without the "."


def test_a_longer_link_than_the_one_given_is_invented():
    sentence = _s("The code is at github.com/martina/demo/tree/main.")

    assert "invented_link" in _link_rules(sentence, given="github.com/martina/demo")


def test_a_link_in_the_signature_is_checked_like_a_sentence():
    draft = _draft().model_copy(update={"signature": "Martina Gómez · github.com/martina"})

    assert "invented_link" in {f.rule for f in check_draft(draft, CONTEXT, WritingStyle())}


def test_a_link_in_the_cv_or_the_style_is_given():
    style = WritingStyle(signature="Martina Gómez · github.com/martina")
    context = draft_context(
        POSTING,
        [],
        [],
        [],
        EVIDENCE,
        style,
        f"{CV}\nPortfolio: https://martina.dev/work",
        "en",
        TODAY,
    )
    draft = _draft(_s("Some of my work is at martina.dev/work."))
    draft = draft.model_copy(update={"signature": style.signature})

    assert check_draft(draft, context, style) == []


@pytest.mark.parametrize(
    "text",
    [
        "I built services in Node.js/Express and Vue.js.",
        "I used ASP.NET/C# and Socket.io at Nimbus.",
        "My demo: [To fill in: link to https://my-project.dev/demo].",
    ],
)
def test_names_with_dots_and_placeholders_are_not_links(text: str):
    assert "invented_link" not in _link_rules(_s(text))


def test_a_semicolon_is_sent_to_the_editor_and_never_deleted():
    # Marked by the user in every variant of the first letter experiment (2026-12-11).
    joined = _s("At Nimbus I built the checkout; 10,000 merchants use it.", "E1")
    failures = check_draft(_draft(joined), CONTEXT, WritingStyle())
    semicolons = [f for f in failures if f.rule == "semicolon"]
    assert [(f.place.index, f.place.sentence) for f in semicolons] == [(1, 1)]
    assert not semicolons[0].truthfulness
    plain = _s("At Nimbus I built the checkout, and 10,000 merchants use it.", "E1")
    assert "semicolon" not in _sentence_rules(plain)
