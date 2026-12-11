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


# The candidate saying what they lack. Allowed only in the letter's one gap sentence, next to
# the real experience it cites; anywhere else it is deleted. Subject and verb together ("i have
# not work*", "no he trabaj*"), never a bare "no tengo": "No tengo dudas de que…" or "I have not
# stopped learning" lack nothing. "had" and "tenido" are left out: "I have never had an outage"
# and "no he tenido incidentes" are achievements.
_LACK_SUBJECTS = ("i have not", "i haven t", "i have never", "i ve never", "i ve not", "i never")
_LACK_VERBS = (
    "work*", "use*", "used", "buil*", "built", "done", "ship*", "deploy*", "led",
    "manag*", "writ*", "wrote", "written", "develop*", "implement*", "design*", "creat*",
    "touch*", "tried", "been exposed", "been involved", "had the chance", "had the opportunity",
)  # fmt: skip
LACK = (
    *(f"{subject} {verb}" for subject in _LACK_SUBJECTS for verb in _LACK_VERBS),
    "i do not have experience", "i don t have experience", "i do not have hands on",
    "i don t have hands on", "i have no experience", "i have no hands on",
    "i have no professional experience", "i lack", "i am not familiar", "i m not familiar",
    "i am not experienced", "i m not experienced", "i am new to", "i m new to", "i have yet to",
    "i ve yet to", "i have limited experience", "i have little experience",
    "no he trabaj*", "no he usad*", "no he utilizad*", "no he construid*", "no he desarrollad*",
    "no he implementad*", "no he disenad*", "no he liderad*", "no he gestionad*",
    "no trabaje con", "no utilice", "nunca trabaje", "nunca use", "nunca utilice",
    "nunca he trabaj*", "nunca he usad*", "no tengo experiencia", "no tengo conocimiento*",
    "no cuento con experiencia", "aun no he", "aun no tengo", "todavia no he", "todavia no tengo",
    "todavia no trabaje", "aun no trabaje", "me falta experiencia", "carezco de",
    "tengo poca experiencia", "tengo experiencia limitada", "no manejo", "no domino",
    "nao trabalhei", "nao usei", "nao utilizei", "nunca trabalhei", "nunca usei",
    "nunca utilizei", "nao tenho experiencia", "nao tenho conhecimento*", "ainda nao trabalhei",
    "ainda nao usei", "ainda nao tenho", "tenho pouca experiencia", "nao domino",
)  # fmt: skip

# The candidate doubting their own ability or understanding: never in a draft, whatever it
# cites. A lack can be bridged with a real experience; a doubt only takes away. "dudo" and
# "i cannot" are left out: "No dudo que…" and "I cannot wait to…" doubt nothing.
DOUBT = (
    "not sure", "not certain", "not confident", "unsure", "not demonstrated",
    "not yet demonstrated", "have not demonstrated", "haven t demonstrated", "not proven",
    "i don t know how", "i do not know how", "i don t know if", "i do not know if", "i doubt",
    "my weakness*",
    "no estoy segur*", "no se si", "no se como", "no estoy convencid*", "no demostre",
    "no he demostrado", "no pude demostrar", "no tengo la certeza", "no tengo certeza",
    "me cuesta", "mi debilidad", "mis debilidades",
    "nao tenho certeza", "nao sei se", "nao sei como", "nao estou segur*", "nao demonstrei",
    "tenho dificuldade*", "minha fraqueza",
)  # fmt: skip
