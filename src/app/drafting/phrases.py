"""Phrases a draft never uses: application clichés, empty buzzwords and flattery.

One list for two readers: the writer's prompt shows it (the guidelines steer), and the
deterministic checks look for it in every draft (the checks enforce). A phrase matches as whole
words, ignoring case and accents, so "proactive" does not catch "proactively".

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
    # Spanish
    "me dirijo a ustedes",
    "me dirijo a usted",
    "por medio de la presente",
    "tengo el agrado",
    "trabajo soñado",
    "apasionado por",
    "apasionada por",
    "proactivo",
    "proactiva",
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
    "proativo",
    "proativa",
    "focado em resultados",
    "focada em resultados",
    "sua renomada empresa",
    # "candidato ideal" is the same in Portuguese: listed once, above
)
