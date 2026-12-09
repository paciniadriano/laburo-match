"""Words the draft checks look for, in English, Spanish and Portuguese, folded (lowercase, no
accents, punctuation as spaces). Matched as whole words; a stem ends in "*"."""

# A draft never states these: the answer is a placeholder the user fills in. Portuguese "visto"
# (visa) is left out: it is also the everyday word for "seen"; "based in" alone would catch
# "your team, based in Santiago", which is about the job.
AUTHORIZATION_OR_LOCATION = (
    "visa", "visas", "sponsor*", "work permit", "authorized to work", "authorised to work",
    "authorization to work", "right to work", "citizen*", "relocat*", "i am based in",
    "i m based in", "i live in",
    "patrocinio", "ciudadan*", "permiso de trabajo", "reubic*", "relocaliz*", "vivo en",
    "resido en", "radicado en", "radicada en",
    "patrocinio", "cidadania", "cidadao", "cidada", "autorizacao de trabalho", "realoca*",
    "moro em", "resido em",
)  # fmt: skip

SALARY = (
    "salary", "salaries", "pay expectation*", "compensation expectation*",
    "salario", "salarial", "sueldo", "remuneracion", "pretension*",
    "salarios", "pretensao", "remuneracao",
)  # fmt: skip

YEAR_WORDS = ("year", "years", "yrs", "ano", "anos")  # folded: "años" becomes "anos"

# Words that tell the three languages apart; shared ones ("de", "que", "para") are left out.
STOPWORDS = {
    "en": frozenset({"the", "and", "with", "my", "your", "of", "to", "is", "have", "for", "at"}),
    "es": frozenset({"el", "los", "las", "y", "con", "mi", "mis", "en", "una", "del", "es"}),
    "pt": frozenset({"o", "os", "e", "em", "com", "meu", "minha", "uma", "do", "da", "nao"}),
}
