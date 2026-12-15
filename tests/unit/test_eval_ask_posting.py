"""The `ask_posting` eval with a scripted model: no cost. It checks the suite runs the product's
own call and quote check on jobs built as the search stores them, and what its gate counts."""

from evals.metrics.ask_posting import Outcome, missing_facts, quotes_as_labelled, score
from evals.suites import ask_posting
from src.models.posting_qa import PostingAnswer
from tests.fakes.fake_llm import FakeLLM

POSTINGS = {
    "datasolved": {
        "fixture": "fixtures/sources/getonbrd/cybersecurity/page-1.json",
        "external_id": (
            "m365-security-compliance-engineer-msp-fluent-english-datasolved-consulting-group-remote"
        ),
    },
    "vertice": {"fixture": "fixtures/postings/synthetic/qa-contradictory-modality.txt"},
}
ITEMS = [
    {
        "key": "pay",
        "job": "datasolved",
        "question": "How much do they pay?",
        "label": {"status": "answered", "facts": [["3500"], ["4500"]], "quotes": [["3,500"]]},
    },
    {
        "key": "equity",
        "job": "datasolved",
        "question": "Do they offer equity?",
        "label": {"status": "not_mentioned"},
    },
    {
        "key": "remote",
        "job": "vertice",
        "question": "¿Es 100% remoto?",
        "label": {"status": "contradictory", "quotes": [["100% remoto"], ["martes y jueves"]]},
    },
]
DATASET = {"postings": POSTINGS, "items": ITEMS}

ANSWERS = {
    "How much do they pay?": PostingAnswer(
        status="answered",
        answer="USD 3,500 to 4,500 a month.",
        quotes=["Salary: USD 3,500–4,500 gross per month", "an invented line"],
    ),
    # A real line read as an answer to a question it does not answer: what the gate catches.
    "Do they offer equity?": PostingAnswer(
        status="answered", answer="Yes, laptop provided.", quotes=["Laptop provided."]
    ),
    "¿Es 100% remoto?": PostingAnswer(
        status="contradictory",
        answer="It says fully remote, and also office days.",
        quotes=[
            "Modalidad: 100% remoto.",
            "Asistencia a nuestra oficina de Palermo los martes y jueves para las ceremonias "
            "del equipo.",
        ],
    ),
}


def _answer(messages) -> PostingAnswer:
    question = messages[-1][1].rsplit("[Question]\n", 1)[1].split("\n")[0]
    return ANSWERS[question]


async def test_the_suite_checks_answers_with_the_products_quote_verification(fake_llm: FakeLLM):
    for _ in range(ask_posting.RUNS * len(ITEMS)):
        fake_llm.script("job_qa", _answer)

    result = await ask_posting.run(DATASET, concurrency=2)

    [first, *_] = result.payload["runs"]
    # The source's block is quoted as the source's; the invented line is dropped.
    assert first["pay"]["quotes"] == [
        "As listed on Get on Board: Salary: USD 3,500–4,500 gross per month"
    ]
    assert result.payload["invented"] == [["equity"]] * 3 and not result.passed
    assert result.payload["correct"] == [2, 2, 2]
    # 5 quotes proposed per run, 4 found (the invented one is not).
    assert (result.payload["proposed_quotes"], result.payload["kept_quotes"]) == (15, 12)
    assert "0 invented answers (gate):      FAIL" in result.report
    [call, *_] = fake_llm.calls_for("job_qa")
    assert "Candidates may live in: Mexico" in call.messages[-1][1]


def test_a_fact_is_found_whatever_thousands_separator_the_answer_uses():
    label = {"status": "answered", "facts": [["3500"], ["4500"], ["CST", "Central"]]}

    found = Outcome("answered", answer="USD 3.500 to 4,500 a month, US Central hours")
    short = Outcome("answered", answer="USD 3,500 a month")

    assert missing_facts(label, found) == []
    assert missing_facts(label, short) == ["4500", "CST"]
    assert missing_facts(label, Outcome("ambiguous", answer="")) == []  # only answers are read


def test_quotes_must_hold_every_labelled_piece_unless_nothing_was_answered():
    label = {"status": "contradictory", "quotes": [["Latin America"], ["Mexico"]]}

    both = Outcome("contradictory", quotes=("Open only to Latin America", "live in: Mexico"))
    one = Outcome("ambiguous", quotes=("Open only to Latin America",))

    assert quotes_as_labelled(label, both) and not quotes_as_labelled(label, one)
    assert quotes_as_labelled(label, Outcome("not_mentioned"))


def test_not_mentioned_for_an_answered_question_is_a_miss_but_not_an_invention():
    items = [{"key": "k", "label": {"status": "answered", "facts": [["3500"]]}}]

    scores = score(items, [{"k": Outcome("not_mentioned")}])

    assert scores.correct == [0] and scores.passed
