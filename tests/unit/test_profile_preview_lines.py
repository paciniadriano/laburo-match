from src.app.profile.diff import FieldChange
from src.app.profile.preview import field_lines


def test_a_first_value_has_no_before_and_a_change_keeps_it():
    """Found in the C4 session: "empty -> Argentina" read as noise during setup, where every
    field is new. A confirmed "none" is a value too, but a first one for a list."""
    lines = field_lines(
        [
            FieldChange("constraints.country", None, "AR"),
            FieldChange("constraints.citizenships", [], ["IT"]),
            FieldChange("preferences.target_roles", ["QA Engineer"], ["QA Engineer", "SDET"]),
        ]
    )

    assert [(line.before, line.after) for line in lines] == [
        ("", "AR"),
        ("", "IT"),
        ("QA Engineer", "QA Engineer, SDET"),
    ]
