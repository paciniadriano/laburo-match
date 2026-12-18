"""A CV's links that only live behind a word reach its text, once, and never with contact data."""

from src.app.profile.cv.hidden_links import LINKS_LABEL, with_hidden_links

PAGES = ["Experience\nFrontend Engineer at Example Studio.", "Projects\nSee my portfolio."]


def test_a_link_hidden_behind_a_word_is_added_at_the_end_of_the_last_page():
    pages = with_hidden_links(PAGES, ["https://github.com/ana-example"])

    assert pages[0] == PAGES[0]
    assert pages[1].endswith(f"\n{LINKS_LABEL} https://github.com/ana-example\n")


def test_a_link_the_text_already_writes_is_not_repeated():
    # Written without the scheme, with www. and no final slash: the letters' check reads them
    # as the same link, so the reading must too.
    pages = ["Portfolio: www.ana-example.dev/work"]

    assert with_hidden_links(pages, ["https://ana-example.dev/work/"]) == pages


def test_links_with_contact_data_are_left_out():
    links = ["https://wa.me/5491155550000", "https://example.com/contact?mail=ana@example.com"]

    assert with_hidden_links(PAGES, links) == PAGES


def test_several_hidden_links_share_one_line_each_once():
    links = ["https://github.com/ana-example", "https://linkedin.com/in/ana-example"]

    pages = with_hidden_links(PAGES, [*links, links[0]])

    assert pages[-1].count(LINKS_LABEL) == 1
    assert pages[-1].endswith(f"{LINKS_LABEL} {links[0]}, {links[1]}\n")


def test_without_links_or_pages_nothing_changes():
    assert with_hidden_links(PAGES, []) == PAGES
    assert with_hidden_links([], ["https://github.com/ana-example"]) == []
