"""The answer to a question about a posting: only quotes found in the job's text survive."""

from src.app.jobs.qa import board_lines, qa_input, verify_answer
from src.db.models import Job
from src.models.posting_qa import PostingAnswer

TEXT = "[description]\nSalary: USD 4,000 per month.\nWe work 100% remote.\nOffice 3 days a week."


def _job(modality: str = "unknown", residence: str = "", office: str = "", salary: str = "") -> Job:
    return Job(
        source="getonbrd",
        salary_text=salary,
        title="Frontend Engineer",
        raw_text=TEXT,
        modality=modality,
        residence_text=residence,
        office_text=office,
    )


def _answer(status: str, *quotes: str, answer: str = "An answer.") -> PostingAnswer:
    return PostingAnswer.model_validate({"status": status, "answer": answer, "quotes": quotes})


def test_an_answer_keeps_the_quotes_found_in_the_posting():
    result = verify_answer(_answer("answered", "Salary:   USD 4,000 per month."), _job())

    assert (result.status, result.quotes) == ("answered", ["Salary:   USD 4,000 per month."])


def test_an_answer_whose_quotes_are_all_invented_is_not_mentioned():
    """An answer with nothing in the posting behind it cannot be shown as the posting's."""
    result = verify_answer(_answer("answered", "Salary: USD 9,000."), _job())

    assert (result.status, result.answer, result.quotes) == ("not_mentioned", "", [])


def test_a_line_the_source_declares_is_quoted_as_the_source_s():
    job = _job("remote", residence="anywhere")

    result = verify_answer(_answer("answered", "Candidates may live in: any country"), job)

    assert result.quotes == ["As listed on Get on Board: Candidates may live in: any country"]


def test_a_contradiction_needs_two_statements():
    one = verify_answer(_answer("contradictory", "We work 100% remote."), _job())
    two = verify_answer(
        _answer("contradictory", "We work 100% remote.", "Office 3 days a week."), _job()
    )

    assert one.status == "ambiguous"
    assert two.status == "contradictory" and len(two.quotes) == 2


def test_not_mentioned_drops_whatever_the_model_quoted():
    result = verify_answer(_answer("not_mentioned", "We work 100% remote.", answer="x"), _job())

    assert (result.answer, result.quotes) == ("", [])


def test_at_most_three_quotes_each_once():
    quotes = ["We work 100% remote."] * 2 + ["Office 3 days a week.", "[description]", "Salary:"]

    result = verify_answer(_answer("answered", *quotes), _job())

    assert result.quotes == ["We work 100% remote.", "Office 3 days a week."]


def test_the_question_goes_last_and_the_source_block_only_when_it_declares_something():
    declared = qa_input(_job("hybrid", office="Santiago, Chile"), "How many office days?")
    silent = qa_input(_job(), "How many office days?")

    assert declared.index(TEXT) < declared.index("[As listed on Get on Board]")
    assert declared.endswith("[Question]\nHow many office days?")
    assert "Office: Santiago, Chile" in declared
    assert "As listed on" not in silent and board_lines(_job()) == []


def test_the_declared_pay_is_in_the_source_block_even_when_the_modality_is_unknown():
    job = _job(salary="105K–120K a year")

    assert board_lines(job) == ["Salary: 105K–120K a year"]
    assert "[As listed on Get on Board]\nSalary: 105K–120K a year" in qa_input(job, "How much?")
    result = verify_answer(_answer("answered", "Salary: 105K–120K a year"), job)
    assert result.quotes == ["As listed on Get on Board: Salary: 105K–120K a year"]


def test_how_the_person_is_hired_and_the_source_s_own_lines_are_quotable():
    job = _job()
    job.employment_type = "part_time"
    job.declared_text = "Perks: flexible hours, pet friendly\nAbout the company: We make maps."

    assert board_lines(job) == [
        "Employment type: part time",
        "Perks: flexible hours, pet friendly",
        "About the company: We make maps.",
    ]
    result = verify_answer(_answer("answered", "pet friendly"), job)
    assert result.quotes == ["As listed on Get on Board: Perks: flexible hours, pet friendly"]


def test_the_level_the_source_declares_is_quotable():
    job = _job()
    job.declared_seniority = "mid"

    assert board_lines(job) == ["Seniority: mid-level"]
