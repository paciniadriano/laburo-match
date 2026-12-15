"""Small text helpers shared by several domains."""

import re
import unicodedata
from collections.abc import Callable, Iterable

# "14 years", "5+ yrs", "20 años" (read on accent-free, lowercase text: "años" -> "anos").
YEARS = re.compile(r"(\d+(?:[.,]\d+)?)\s*\+?\s*(?:years?|yrs|anos?)\b")


_KEPT_CONTROLS = {"\n", "\t"}


def visible_text(text: str) -> str:
    """Text as a person sees it: line breaks as "\n", without format characters (Cf: zero-width
    and the like) or control characters (Cc) other than line breaks and tabs. Both are invisible
    to a person and can carry text only a model would read."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return "".join(
        char
        for char in text
        if char in _KEPT_CONTROLS or unicodedata.category(char) not in ("Cf", "Cc")
    )


def stated_years(text: str) -> list[float]:
    """Every "N years" a text states, in any of the languages drafts are written in."""
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return [float(match.group(1).replace(",", ".")) for match in YEARS.finditer(plain)]


def normalize_name(name: str) -> str:
    """Lowercase with collapsed spaces: the key used to compare names."""
    return " ".join(name.lower().split())


def fold(text: str) -> str:
    """Lowercase, accents removed, punctuation turned into spaces: a form that compares reliably.

    "México", "MEXICO" and "mexico." all fold to "mexico"; "U.S.A." folds to "u s a".
    """
    import re
    import unicodedata

    plain = unicodedata.normalize("NFKD", text.lower()).encode("ascii", "ignore").decode()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", plain).split())


def name_tokens(text: str) -> list[str]:
    """The words of a text as names are written: lowercase, without accents, keeping the
    symbols that are part of technology and company names and nothing else.

    `.` stays inside a word (".NET", "Node.js", "ASP.NET") and ends nothing else ("with Java."
    is "java"); `#` and `+` stay at the end of a word ("C#", "C++", "17+") and separate
    otherwise ("React+Node"); `&` stays between letters ("R&D", "AT&T"). Every other symbol,
    the hyphen included ("Java-based", "front-end"), separates words.
    """
    import re
    import unicodedata

    plain = unicodedata.normalize("NFKD", text.lower()).encode("ascii", "ignore").decode()
    plain = re.sub(r"\.(?![a-z0-9])", " ", plain)
    plain = re.sub(r"[#+](?=[a-z0-9])", " ", plain)
    plain = re.sub(r"(?<![a-z0-9])&|&(?![a-z0-9])", " ", plain)
    return re.sub(r"[^a-z0-9.#+&]+", " ", plain).split()


def has_word(text: str, words: tuple[str, ...]) -> bool:
    """Any of the names, as whole words: "crypto" is not "cryptography", "Java" is not
    "JavaScript", "C#" is not "C++" or "C", ".NET" is not "net". See `_matches`."""
    tokens = name_tokens(text)
    return any(_matches(name_tokens(word), tokens) for word in words)


def _matches(name: list[str], text: list[str]) -> bool:
    """A name is found when its words come in a row, the first one possibly the part of a
    word from an inner dot (".net" in "asp.net"); or, in compact form (no spaces, no inner
    dots), as one or two words in a row ("Node.js" = "NodeJS" = "Node JS"), or as that plus
    "js": a name also matches its JavaScript form ("Node" = "Node.js"), never the other way
    ("Node.js" is not any "node"). A name that starts with a dot has no compact form."""
    if not name:
        return False
    size = len(name)
    for start in range(len(text) - size + 1):
        if name[0] in _views(text[start]) and text[start + 1 : start + size] == name[1:]:
            return True
    if name[0].startswith("."):
        return False
    compact = _compact("".join(name))
    windows = [_compact(token) for token in text]
    windows += [_compact(a + b) for a, b in zip(text, text[1:], strict=False)]
    return compact in windows or compact + "js" in windows


def _views(token: str) -> set[str]:
    """The word itself and its parts from each inner dot: "asp.net" -> {"asp.net", ".net"}."""
    return {token} | {token[index:] for index, char in enumerate(token) if char == "." and index}


def _compact(token: str) -> str:
    return token.replace(".", "")


def skill_key(name: str) -> str:
    """The form two skill names are one skill in, by the rules of the one name matcher
    (`has_word`): case and accents aside, spacing, hyphens and dots aside ("ASP .NET" =
    "ASP.NET", "front-end" = "frontend"), and a name is its JavaScript form ("React" =
    "ReactJS" = "React.js", "NodeJS" = "Node.js"); "#" and "+" stay, so C, C# and C++ differ.
    Accepted: ReAct, an agent pattern, is React; people write it with what it is ("ReAct
    agent"), and variant spellings of one skill are far more common."""
    compact = "".join(name_tokens(name)).replace(".", "")
    return compact[:-2] if compact.endswith("js") and len(compact) > 2 else compact


def same_skill_name(a: str, b: str) -> bool:
    return skill_key(a) == skill_key(b)


def group_same_skills[T](items: Iterable[T], name: Callable[[T], str]) -> list[list[T]]:
    """Items grouped by `skill_key`, in the order first met."""
    groups: dict[str, list[T]] = {}
    for item in items:
        groups.setdefault(skill_key(name(item)), []).append(item)
    return list(groups.values())
