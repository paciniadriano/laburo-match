"""One told skill per name: what the user tells again joins what they told before."""

from src.app.profile.merge import join_told_duplicates, same_told_skill
from src.db.models import Evidence


def _skill(label: str, name: str, quote: str, **fields: object) -> Evidence:
    defaults: dict[str, object] = {
        "kind": "skill",
        "source": "user",
        "active": True,
        "strength": "detailed",
        "based_on": [],
        "periods": [],
    }
    return Evidence(label=label, name=name, quote=quote, **(defaults | fields))


def test_told_twice_joins_into_the_oldest_keeping_every_statement_and_the_latest_level():
    rows = [
        _skill("E27", "Python", "I used it at Publicis", strength="mention", based_on=["E1"]),
        _skill("E34", "Python", "Good level, learned in courses"),
        _skill("E81", "Python", "Tech stack at Publicis: Python", based_on=["E1", "E3"]),
    ]

    (joined,) = join_told_duplicates(rows)

    kept = joined.kept
    assert kept.label == "E27"  # the label cached links and earlier letters cite
    assert kept.based_on == ["E1", "E3"]
    assert kept.quote.splitlines() == [
        "I used it at Publicis",
        "Good level, learned in courses",
        "Tech stack at Publicis: Python",
    ]
    assert kept.strength == "detailed"  # the latest statement: how they rate themselves now
    assert [row.active for row in rows] == [True, False, False]  # deactivated, never deleted


def test_names_written_differently_are_one_skill():
    rows = [_skill("E9", "ASP .NET", "ASP .NET at work"), _skill("E71", "ASP.NET", "ASP.NET too")]

    (joined,) = join_told_duplicates(rows)

    assert joined.kept.label == "E9" and not rows[1].active


def test_a_cv_skill_and_a_told_one_stay_two_rows():
    """A new CV replaces the CV's row and re-points the told one; joined, the told words would
    carry an old CV's line, and the next CV would add the skill again anyway."""
    rows = [
        _skill("E11", "Angular", "Front-end: Angular, React", source="cv"),
        _skill("E73", "Angular", "Tech stack at Publicis: Angular"),
    ]

    assert join_told_duplicates(rows) == []
    assert all(row.active for row in rows)
    assert same_told_skill(rows, "angular") is rows[1]


def test_a_statement_already_kept_is_not_repeated():
    rows = [_skill("E1", "C#", "C#: yes, at Publicis"), _skill("E2", "C#", "C#: yes, at Publicis")]

    (joined,) = join_told_duplicates(rows)

    assert joined.kept.quote == "C#: yes, at Publicis"


def test_variant_spellings_of_one_skill_are_joined_and_a_named_pattern_is_not():
    rows = [
        _skill("E10", "ReactJS", "ReactJS at work"),
        _skill("E11", "Reactjs", "Reactjs too"),
        _skill("E12", "React.js", "And React.js"),
        _skill("E54", "ReAct agent pattern", "Built a ReAct agent"),
    ]

    (joined,) = join_told_duplicates(rows)

    assert joined.kept.label == "E10"
    assert [row.label for row in joined.absorbed] == ["E11", "E12"]
    assert rows[3].active
