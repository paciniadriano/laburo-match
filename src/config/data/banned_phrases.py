"""Phrases a draft never uses: application clichés, empty buzzwords and flattery.

One list for two readers: the draft prompts show it (the guidelines steer), and the
deterministic checks look for it in every draft (the checks enforce). A phrase matches as whole
words, ignoring case, accents and hyphens, so "proactive" does not catch "proactively" and
"detail-oriented" catches "detail oriented".

Only phrases that carry no information in any context belong here: a recruiter skims past them,
and a word that can describe a real fact ("led", "team") never does.
"""

BANNED_PHRASES: tuple[str, ...] = (
    # English
    "i am writing to express my interest",
    "i am excited to apply",
    "i am thrilled",
    "dream job",
    "passionate about",
    "team player",
    "hard worker",
    "go-getter",
    "self-starter",
    "results-driven",
    "detail-oriented",
    "think outside the box",
    "hit the ground running",
    "synergy",
    "proven track record",
    "your esteemed company",
    "your prestigious company",
    "i believe i would be a great fit",
    "perfect fit",
    "fast learner",
    "quick learner",
    # Words that mark text as machine-written and that people hardly use in a letter
    "delve",
    "tapestry",
    "realm",
    "embark on",
    # Spanish
    "me dirijo a ustedes",
    "me dirijo a usted",
    "por medio de la presente",
    "tengo el agrado",
    "trabajo soñado",
    "apasionado por",
    "apasionada por",
    "soy proactivo",
    "soy proactiva",
    "persona proactiva",
    "perfil proactivo",
    "aprendo rápido",
    "me considero",
    "dar lo mejor de mí",
    "ponerme la camiseta",
    "sin otro particular",
    "orientado a resultados",
    "orientada a resultados",
    "pensar fuera de la caja",
    "su prestigiosa empresa",
    "su prestigiosa compañía",
    "candidato ideal",
    "candidata ideal",
    # Portuguese
    "venho por meio desta",
    "emprego dos sonhos",
    "apaixonado por",
    "apaixonada por",
    "sou proativo",
    "sou proativa",
    "pessoa proativa",
    "vestir a camisa",
    "sem mais para o momento",
    "focado em resultados",
    "focada em resultados",
    "sua renomada empresa",
    # "candidato ideal" and "aprendo rápido" are the same in Portuguese: listed once, above
)
