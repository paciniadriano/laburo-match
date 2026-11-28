"""Blocks a CV template repeats on every page are removed; real repeated lines stay."""

from src.app.profile.cv.repeated_blocks import drop_repeated_blocks

SIDEBAR = ["CONTACT", "Example City, Exampleland", "SKILLS", "React", "TypeScript"]


def test_a_sidebar_copied_into_page_two_is_removed():
    page_1 = "\n".join(["Experience", "Frontend Engineer at Example Studio", *SIDEBAR])
    # The parser interleaves the copy with page two, blank lines included.
    page_2 = "\n".join(
        ["Backend Developer at Sample Labs", "", *SIDEBAR[:3], "", *SIDEBAR[3:], "Built APIs"]
    )

    cleaned = drop_repeated_blocks([page_1, page_2])

    assert cleaned[0] == page_1  # the first page is never touched
    assert [line for line in cleaned[1].splitlines() if line.strip()] == [
        "Backend Developer at Sample Labs",
        "Built APIs",
    ]


def test_single_repeated_lines_are_real_content_and_stay():
    page_1 = "\n".join(["Developer at Example Bank", "Example City, Exampleland", "Page 1"])
    page_2 = "\n".join(["Developer at Sample Media", "Example City, Exampleland", "Jira", "Git"])

    assert drop_repeated_blocks([page_1, page_2])[1] == page_2


def test_a_page_with_nothing_to_drop_is_unchanged_to_the_byte():
    pages = ["First page\n", "Second page\n\n"]  # the parser ends pages with newlines

    assert drop_repeated_blocks(pages) == pages


def test_a_run_shorter_than_a_block_stays():
    page_1 = "\n".join(SIDEBAR)
    page_2 = "\n".join([*SIDEBAR[:3], "Something new"])

    assert drop_repeated_blocks([page_1, page_2])[1] == page_2


def test_a_block_at_the_end_of_the_page_is_removed():
    page_2 = "\n".join(["Courses", *SIDEBAR])

    assert drop_repeated_blocks(["\n".join(SIDEBAR), page_2])[1] == "Courses"
