from datetime import date
from typing import Any

from src.app.matching.job_match import gap_entries
from src.app.matching.match import atom_needs, level_requirements, professional_years
from src.db.models import Evidence
from src.models.atom_linking import EvidenceLink
from src.models.job_facts import Requirement
from src.models.matching import RequirementLevel
from src.models.requirement_split import AtomGroup
from tests.factories import make_requirement

TODAY = date(2026, 12, 3)


def _evidence(label: str, kind: str = "skill", **columns: Any) -> Evidence:
    defaults = {"strength": "detailed", "active": True, "quote": "", "periods": [], "based_on": []}
    return Evidence(label=label, kind=kind, name=label, **(defaults | columns))


JOB = _evidence("E1", "experience", periods=[["2020-12-03", None]])  # 6 years
OLD_JOB = _evidence("E2", "experience", periods=[["2018-12-03", "2021-12-03"]])  # overlaps 1 year
REACT = _evidence("E5", based_on=["E1"])
ENGLISH = _evidence("L1", "language", language="en", cefr="B2", level_source="self_assessed")
EVIDENCE = [JOB, OLD_JOB, REACT, ENGLISH]
DIRECT_REACT = [EvidenceLink(evidence_id="E5", relation="direct")]


def test_each_requirement_gets_a_level_in_the_posting_order():
    requirements = [
        make_requirement(text="React or Vue", min_years=3),
        make_requirement(text="English", type="language", language="en", cefr="C1"),
        make_requirement(text="Teamwork", type="soft"),
    ]
    groups = {"r0": AtomGroup(key="r0", combinator="any", atoms=["React", "Vue"])}

    levels = level_requirements(requirements, groups, {"react": DIRECT_REACT}, EVIDENCE, TODAY)

    # React rests on a job but is linked alone: used there, for how long the CV does not say.
    assert [(level.level, level.reason) for level in levels] == [
        ("partial", "years_not_shown"),
        ("partial", "cefr_lower"),
        ("not_assessable", "soft_skill"),
    ]


def test_atoms_are_found_by_their_key_whatever_the_spelling():
    groups = {"r0": AtomGroup(key="r0", combinator="all", atoms=["re-act"])}

    [level] = level_requirements(
        [make_requirement()], groups, {"react": DIRECT_REACT}, EVIDENCE, TODAY
    )

    assert level.level == "met"


def test_a_requirement_without_a_split_is_one_atom_and_an_unlinked_atom_is_missing():
    [level] = level_requirements(
        [make_requirement(text="Kubernetes")], {}, {"react": DIRECT_REACT}, EVIDENCE, TODAY
    )

    assert level.level == "missing"


def test_the_parts_without_evidence_are_what_the_user_can_be_asked_about():
    """In `all` each uncovered atom counts alone; an `any` missing whole lists each alternative,
    so it adds to the same questions as jobs asking for one of them; a partly covered `any` asks
    nothing; a code type has no atoms."""
    requirements = [
        make_requirement(text="React, Kubernetes and Terraform"),
        make_requirement(text="Vue or Angular"),
        make_requirement(text="React or Svelte"),
        make_requirement(text="English", type="language", language="en", cefr="C1"),
    ]
    groups = {
        "r0": AtomGroup(key="r0", combinator="all", atoms=["React", "Kubernetes", "Terraform"]),
        "r1": AtomGroup(key="r1", combinator="any", atoms=["Vue", "Angular"]),
        "r2": AtomGroup(key="r2", combinator="any", atoms=["React", "Svelte"]),
    }

    levels = level_requirements(requirements, groups, {"react": DIRECT_REACT}, EVIDENCE, TODAY)

    assert [level.missing for level in levels] == [
        ["Kubernetes", "Terraform"],
        ["Vue", "Angular"],
        [],
        [],
    ]


# "Software development" linked to both jobs: the work this posting is about.
DEVELOPMENT = make_requirement(text="Software development")
DEVELOPMENT_SPLIT = {"r0": AtomGroup(key="r0", combinator="all", atoms=["Software development"])}
DIRECT_JOBS = {
    "softwaredevelopment": [
        EvidenceLink(evidence_id="E1", relation="direct"),
        EvidenceLink(evidence_id="E2", relation="direct"),
    ]
}


def _degree() -> Requirement:
    return make_requirement(
        text="Bachelor's degree",
        type="education",
        education_level="bachelor",
        equivalent_experience_ok=True,
        min_years=6,
    )


def test_equivalent_experience_weighs_the_jobs_linked_to_the_posting_once():
    # 2018-12 to today with the overlap counted once: 8 years.
    levels = level_requirements(
        [DEVELOPMENT, _degree()], DEVELOPMENT_SPLIT, DIRECT_JOBS, EVIDENCE, TODAY
    )

    assert (levels[1].level, levels[1].reason) == ("met", "equivalent_experience")


def test_a_job_the_posting_links_to_nothing_is_not_equivalent_experience():
    # Eight years of paid work, none of it linked to anything this posting asks.
    assert round(professional_years(EVIDENCE, TODAY)) == 8

    [level] = level_requirements([_degree()], {}, {}, EVIDENCE, TODAY)

    assert level.level == "missing"


def _general(text: str = "5+ years of experience", min_years: float = 5) -> Requirement:
    return make_requirement(text=text, type="experience", min_years=min_years)


def test_years_of_experience_with_no_subject_count_the_jobs_linked_to_the_posting():
    levels = level_requirements(
        [DEVELOPMENT, _general()], DEVELOPMENT_SPLIT, DIRECT_JOBS, EVIDENCE, TODAY
    )

    assert (levels[1].level, levels[1].reason) == ("met", "relevant_years_enough")
    assert round(levels[1].years or 0) == 8
    assert levels[1].evidence == ["E1", "E2"]


def test_fewer_relevant_years_than_asked_is_partial_and_none_is_missing():
    only_new = {"softwaredevelopment": [EvidenceLink(evidence_id="E1", relation="direct")]}

    short = level_requirements(
        [DEVELOPMENT, _general("10 years of experience", 10)],
        DEVELOPMENT_SPLIT,
        only_new,
        EVIDENCE,
        TODAY,
    )[1]
    none = level_requirements([_general()], {}, {}, EVIDENCE, TODAY)[0]

    assert (short.level, short.reason, short.gap_size) == (
        "partial",
        "relevant_years_short",
        "small",
    )
    assert (none.level, none.reason) == ("missing", "no_relevant_work")


def test_a_linked_skill_brings_the_jobs_it_was_used_at():
    # React rests on E1 (6 years): the linker links the skill, the years are E1's.
    react_split = {"r0": AtomGroup(key="r0", combinator="all", atoms=["React"])}

    level = level_requirements(
        [make_requirement(text="React"), _general()],
        react_split,
        {"react": DIRECT_REACT},
        EVIDENCE,
        TODAY,
    )[1]

    assert (level.level, level.evidence) == ("met", ["E1"])
    assert round(level.years or 0) == 6


def test_a_related_job_or_a_skill_used_nowhere_never_counts_as_relevant_work():
    links = {
        "softwaredevelopment": [
            EvidenceLink(evidence_id="E1", relation="related"),
            EvidenceLink(evidence_id="L1", relation="direct"),
        ]
    }

    level = level_requirements(
        [DEVELOPMENT, _general()], DEVELOPMENT_SPLIT, links, EVIDENCE, TODAY
    )[1]

    assert level.level == "missing"


def test_a_range_from_zero_asks_for_nothing_and_is_not_scored():
    [level] = level_requirements(
        [_general("0 a 3 años de experiencia", 0)], {}, {}, EVIDENCE, TODAY
    )

    assert (level.level, level.reason) == ("not_assessable", "no_minimum")


def test_years_of_experience_with_no_subject_are_never_sent_to_the_linker():
    split = {
        **DEVELOPMENT_SPLIT,
        "r1": AtomGroup(key="r1", combinator="all", atoms=["5+ years of experience"]),
    }

    assert list(atom_needs([DEVELOPMENT, _general()], split)) == ["softwaredevelopment"]


def test_the_requirement_qualifier_reaches_the_atoms():
    listed_git = _evidence("E21", strength="mention")
    requirements = [make_requirement(text="Git"), make_requirement(text="Git", qualifier="strong")]
    groups = {key: AtomGroup(key=key, combinator="all", atoms=["Git"]) for key in ("r0", "r1")}
    links = {"git": [EvidenceLink(evidence_id="E21", relation="direct")]}

    [plain, strong] = level_requirements(
        requirements, groups, links, [*EVIDENCE, listed_git], TODAY
    )

    assert (plain.level, strong.level) == ("met", "partial")


def test_parts_the_cv_only_lists_at_a_level_asked_are_what_the_user_can_be_asked_where():
    """ "Solid HTML, CSS and REST" with HTML and CSS only listed asks about those two; a listed
    part asking for years asks nothing (the answer would not show years); an `any` with a met
    alternative asks nothing."""
    listed = [_evidence(name, strength="mention") for name in ("HTML", "CSS", "Git")]
    requirements = [
        make_requirement(text="HTML, CSS and React", qualifier="solid"),
        make_requirement(text="Git", qualifier="strong", min_years=3),
        make_requirement(text="HTML or React", qualifier="solid"),
    ]
    groups = {
        "r0": AtomGroup(key="r0", combinator="all", atoms=["HTML", "CSS", "React"]),
        "r1": AtomGroup(key="r1", combinator="all", atoms=["Git"]),
        "r2": AtomGroup(key="r2", combinator="any", atoms=["HTML", "React"]),
    }
    links = {
        name.lower(): [EvidenceLink(evidence_id=name, relation="direct")]
        for name in ("HTML", "CSS", "Git")
    } | {"react": DIRECT_REACT}

    levels = level_requirements(requirements, groups, links, [*EVIDENCE, *listed], TODAY)

    assert [level.listed_only for level in levels] == [["HTML", "CSS"], [], []]
    assert levels[0].level == "partial" and levels[0].missing == []


def test_parts_an_item_read_from_the_cv_shows_carry_its_labels():
    """A front-end job read from the CV shows JavaScript; in "Vue or Svelte" only the one
    linked; a basic item, an item the user told and a related one show nothing."""
    front_end = _evidence("E7", "experience", source="cv")
    basic = _evidence("E8", source="user", strength="weak")
    told = _evidence("E9", source="user")
    requirements = [
        make_requirement(text="JavaScript and Docker"),
        make_requirement(text="Vue or Svelte"),
        make_requirement(text="Azure"),
    ]
    groups = {
        "r0": AtomGroup(key="r0", combinator="all", atoms=["JavaScript", "Docker"]),
        "r1": AtomGroup(key="r1", combinator="any", atoms=["Vue", "Svelte"]),
        "r2": AtomGroup(key="r2", combinator="all", atoms=["Azure"]),
    }
    links = {
        "javascript": [EvidenceLink(evidence_id="E7", relation="direct")],
        "docker": [EvidenceLink(evidence_id="E8", relation="direct")],
        "vue": [EvidenceLink(evidence_id="E7", relation="direct")],
        "svelte": [EvidenceLink(evidence_id="E7", relation="related")],
        "azure": [EvidenceLink(evidence_id="E9", relation="direct")],
    }

    levels = level_requirements(requirements, groups, links, [front_end, basic, told], TODAY)

    assert [level.cv_shown for level in levels] == [{"JavaScript": ["E7"]}, {"Vue": ["E7"]}, {}]


def test_atom_needs_lists_each_atom_once_with_the_most_years_asked():
    requirements = [
        make_requirement(text="React or Vue", min_years=2),
        make_requirement(text="Senior React", min_years=5),
        make_requirement(text="English", type="language", language="en"),  # compared in code
        make_requirement(text="GraphQL"),  # the split lacks it: its own text is the atom
        make_requirement(text="Strong GraphQL", qualifier="strong"),
    ]
    groups = {
        "r0": AtomGroup(key="r0", combinator="any", atoms=["React", "Vue"]),
        "r1": AtomGroup(key="r1", combinator="all", atoms=["react"]),
        "r4": AtomGroup(key="r4", combinator="all", atoms=["GraphQL"]),
    }

    needs = atom_needs(requirements, groups)

    assert {k: (n.text, n.min_years, n.qualified) for k, n in needs.items()} == {
        "react": ("React", 5, False),  # first spelling seen, most years of the two requirements
        "vue": ("Vue", 2, False),
        "graphql": ("GraphQL", 0, True),  # one requirement asks a level of it
    }


def test_gaps_put_what_matters_most_first():
    requirements = [
        make_requirement(text="Figma", required="nice_to_have"),
        make_requirement(text="Docker", required="required"),
        make_requirement(text="React", required="required"),
        make_requirement(text="Kubernetes", required="required"),
        make_requirement(text="AWS", required="unspecified"),
        make_requirement(text="Teamwork", type="soft"),
    ]
    levels = [
        RequirementLevel(level="missing", reason="no_evidence"),
        RequirementLevel(level="partial", reason="weak_mention"),
        RequirementLevel(level="met", reason="shown_in_use"),  # met: not a gap
        RequirementLevel(level="missing", reason="no_evidence"),
        RequirementLevel(level="missing", reason="no_evidence"),
        RequirementLevel(level="not_assessable", reason="soft_skill"),  # never a gap
    ]

    gaps = gap_entries(requirements, levels)

    assert [gap.text for gap in gaps] == ["Kubernetes", "Docker", "AWS", "Figma"]
