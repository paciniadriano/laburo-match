import pytest

from src.core.text import has_word, normalize_name, same_skill_name


def test_normalize_name_ignores_case_and_extra_spaces():
    assert normalize_name("  Next.JS  ") == "next.js"
    assert normalize_name("Senior  Frontend   Engineer") == "senior frontend engineer"


@pytest.mark.parametrize(
    ("text", "name", "found"),
    [
        # Whole words, whatever ends the sentence or joins two names.
        ("experience with Java.", "Java", True),
        ("JavaScript and TypeScript", "Java", False),
        ("Java/Spring Boot", "Java", True),
        ("Java-based services", "Java", True),
        ("React+Node", "React", True),
        ("Angular 17+ Java", "Java", True),
        ("cryptography", "crypto", False),
        ("Educación", "educacion", True),
        # The symbols that are part of names: C, C# and C++ are three languages.
        ("C++ and C", "C#", False),
        ("C# .NET Core", "C#", True),
        ("C++ developer", "C", False),
        ("ASP.NET MVC", ".NET", True),
        (".NET Core, Java, and React", ".NET", True),
        ("net salary", ".NET", False),
        ("R&D Engineer", "R", False),
        ("AT&T", "AT&T", True),
        ("React & Node", "React", True),
        # Company names keep matching across punctuation and spacing.
        ("Acme, Inc.", "Acme Inc", True),
        ("Acme Corp", "Acme", True),
        ("Acmetrics", "Acme", False),
        ("Mercado Libre", "MercadoLibre", True),
        # One spelling, written together, apart or with a dot.
        ("NodeJS", "Node.js", True),
        ("Node JS", "Node.js", True),
        ("SpringBoot", "Spring Boot", True),
        # A name matches its JavaScript form, never the other way round.
        ("Node.js", "Node", True),
        ("NodeJS", "Node", True),
        ("Vue.js 3", "Vue", True),
        ("Desarrollador Node", "Node", True),
        ("cluster node pools", "Node.js", False),
        ("express your ideas", "Express.js", False),
        # Accepted limits: a hyphen separates, and no alias table.
        ("Objective-C", "C", True),
        ("Golang", "Go", False),
    ],
)
def test_names_are_found_as_whole_words_keeping_their_symbols(text: str, name: str, found: bool):
    assert has_word(text, (name,)) is found


@pytest.mark.parametrize(
    ("a", "b", "same"),
    [
        ("ASP .NET", "ASP.NET", True),  # spacing and dots aside
        ("docker", "Docker", True),  # case aside
        ("Postgresql", "PostgreSQL", True),
        ("ReactJS", "Reactjs", True),
        ("React", "React.js", True),  # a name is its JavaScript form
        ("NodeJS", "Node.js", True),
        ("Front-end", "frontend", True),
        ("C#", "C++", False),  # "#" and "+" are part of the name
        ("C", "C#", False),
        ("Java", "JavaScript", False),
        ("JS", "J", False),  # "js" alone is a name, not a suffix
        ("ReAct agent", "React", False),
        ("ReAct", "React", True),  # accepted: people write it with what it is
    ],
)
def test_same_skill_name(a: str, b: str, same: bool):
    assert same_skill_name(a, b) is same
    assert same_skill_name(b, a) is same
