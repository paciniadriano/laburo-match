"""What a host sees of the prompts: names and texts. No database needed."""

from fastmcp import Client
from mcp.types import TextContent

from src.config.settings import Settings
from src.prompts import fragments
from src.prompts.workflow import review_jobs_prompt, server_instructions
from src.server import create_mcp_server


def _server():
    return create_mcp_server(Settings.from_env_file(None), sources=[])


async def _prompt_text(name: str = "setup_profile") -> str:
    async with Client(_server()) as client:
        result = await client.get_prompt(name)
    (message,) = result.messages
    assert message.role == "user"
    assert isinstance(message.content, TextContent)
    return message.content.text


async def test_the_server_offers_the_prompts_of_this_phase():
    async with Client(_server()) as client:
        prompts = {prompt.name: prompt for prompt in await client.list_prompts()}

    assert set(prompts) == {"setup_profile", "review_jobs"}
    for prompt in prompts.values():
        assert prompt.arguments in (None, [])  # the user just picks it


async def test_setup_profile_stops_twice_for_the_user():
    text = await _prompt_text()

    assert text.count("STOP.") == 2
    # Answer first, preview second, apply last: the stops sit between them.
    first_stop = text.index("STOP.")
    second_stop = text.index("STOP.", first_stop + 1)
    assert text.index("build_profile") < first_stop < text.index("update_profile")
    assert text.index("update_profile") < second_stop < text.index("apply=true")


async def test_prompt_and_instructions_share_the_same_rules():
    text = await _prompt_text()
    instructions = server_instructions()

    for rule in fragments.HOST_RULES:
        assert rule in text
        assert rule in instructions


async def test_review_jobs_asks_first_then_shows_the_jobs_and_stops_before_each_change():
    """Questions before any job (their answers change the cards), a stop before applying a
    change, one after the jobs are shown, one for the parts a user who says a fit is wrong has,
    and one after each draft, so the user approves or changes what they will send."""
    text = await _prompt_text("review_jobs")

    assert text.count("STOP.") == 6
    stops = [i for i, _ in enumerate(text) if text.startswith("STOP.", i)]
    questions, preview, jobs, fit, draft, changed = stops
    assert text.index("screen_batch") < questions < text.index("update_profile") < preview
    assert preview < text.index("apply=true") < text.index("Call list_jobs") < jobs
    assert jobs < text.index("explain_match")
    assert jobs < text.index("They say a fit is wrong") < fit < text.index("fit_wrong=")
    assert jobs < text.index("draft_application") < draft < text.index("`feedback`") < changed
    assert changed < text.index("record_decision with status 'applied'")


async def test_every_text_tells_the_host_to_show_the_example_phrases_once():
    """A new user learns what they can say from the system itself, without a README, whichever
    text the host read first; the host, not the server, knows whether it already showed them."""
    texts = [await _prompt_text(), await _prompt_text("review_jobs"), server_instructions()]

    for text in texts:
        assert fragments.CAPABILITIES in text
    assert "Once per conversation" in fragments.CAPABILITIES


async def test_a_page_of_jobs_offers_the_next_page_not_the_whole_menu():
    """The menu of verbs on every list_jobs page was repeated 4 times in one session."""
    text = await _prompt_text("review_jobs")
    step_4 = text[text.index("4. Call list_jobs") : text.index("5. Act on")]

    assert "next page" in step_4
    assert "Do not list on every page what else they can do" in step_4
    for verb in ("explain any card", "save, archive or mark as applied"):
        assert verb not in step_4


async def test_both_workflows_ask_to_spell_out_numbered_answers():
    # The server never sees the host's numbered list: "1-Yes" reached it as is.
    for name in ("setup_profile", "review_jobs"):
        assert fragments.NUMBERED_ANSWERS in await _prompt_text(name)


async def test_the_workflow_tool_returns_exactly_the_prompt():
    """Hosts without prompts get the same recipe, word for word."""
    async with Client(_server()) as client:
        for name in ("setup_profile", "review_jobs"):
            result = await client.call_tool("get_workflow_instructions", {"workflow": name})
            assert result.structured_content is not None
            assert result.structured_content["instructions"] == await _prompt_text(name)


async def test_no_text_names_a_tool_the_server_does_not_offer():
    """A recipe naming a later phase's tool would send the host into an error."""
    later: set[str] = set()  # none left: phase 8 brought the last one (delete_my_data)
    texts = [await _prompt_text(), await _prompt_text("review_jobs"), server_instructions()]
    async with Client(_server()) as client:
        offered = {tool.name for tool in await client.list_tools()}

    assert later.isdisjoint(offered)  # when one arrives, move it out of `later`
    assert "delete_my_data" in offered
    for text in texts:
        assert not [name for name in later if name in text]
    assert {"explain_match", "ask_posting", "analyze_posting"} <= offered


def test_the_instructions_stay_short():
    assert len(server_instructions().splitlines()) <= 8


async def test_every_posting_is_pasted_and_the_user_learns_why():
    """No one reads a posting's page, to avoid possible legal problems with what job sites
    allow: the user learns it from the start, and every channel a host reads says it, since a
    host may not read the instructions."""
    async with Client(_server()) as client:
        tools = {tool.name: tool for tool in await client.list_tools()}
    recipes = await _prompt_text() + await _prompt_text("review_jobs")

    for text in (server_instructions(), recipes):
        assert fragments.SHARE_A_POSTING in text
    assert fragments.PASTE_A_POSTING in recipes
    for text in (fragments.SHARE_A_POSTING, fragments.PASTE_A_POSTING):
        assert "legal problems" in text
    description = tools["analyze_posting"].description or ""
    assert "Never open a posting's link, even with your own web tools" in description
    assert "legal problems" in description
    assert "say that is why, in one line" in description


async def test_the_host_says_what_does_not_come_from_laburo_match():
    """In the instructions and in list_jobs, which every job search calls: a host may not read
    the instructions. The capabilities say where laburo-match ends."""
    async with Client(_server()) as client:
        tools = {tool.name: tool for tool in await client.list_tools()}
    instructions = server_instructions()
    recipes = await _prompt_text() + await _prompt_text("review_jobs")

    for text in (tools["list_jobs"].description or "", instructions, recipes):
        assert fragments.SAID_AS_YOURS in text
    assert "does not look for companies" in instructions


async def test_the_user_learns_they_can_ask_which_roles_suit_them():
    """The host answers as its own, grounded in the profile and the jobs the user fits best."""
    recipes = await _prompt_text() + await _prompt_text("review_jobs")

    assert "'which roles suit me?'" in server_instructions()
    assert fragments.RECOMMEND_ROLES in recipes


async def test_several_letters_are_written_one_at_a_time_wherever_the_host_reads():
    """Naming several jobs is not asking for every letter at once. The host decides before the
    call (the tool's description) and after the first letter (its hint); the recipe agrees."""
    from src.prompts import next_steps
    from src.tools.draft_application import _DONE_HINT

    async with Client(_server()) as client:
        tools = {tool.name: tool for tool in await client.list_tools()}
    recipes = await _prompt_text() + await _prompt_text("review_jobs")

    for text in (tools["draft_application"].description or "", _DONE_HINT, recipes):
        assert next_steps.ONE_LETTER_AT_A_TIME in text
    assert "write only the first one" in next_steps.ONE_LETTER_AT_A_TIME


async def test_each_step_ends_with_its_next_step_in_the_hint_and_in_the_recipe():
    """A new user learns what to do next when a step ends. The hint and the recipe carry the
    same sentence, so the host says it whichever text it follows."""
    from src.app.screening.report import _hint as screening_hint
    from src.app.search.hint import search_next_step
    from src.prompts import next_steps
    from src.tools.draft_application import _DONE_HINT
    from src.tools.record_decision import _HINTS
    from src.tools.update_profile import APPLIED_HINT

    hints = {
        next_steps.FIND_JOBS: APPLIED_HINT,
        next_steps.NO_NEW_JOBS: search_next_step(to_screen=0, over_cap=0),
        next_steps.TOTALS: screening_hint(pending=0, failed=0, has_questions=False),
        next_steps.SEE_FILTERED: screening_hint(pending=0, failed=0, has_questions=False),
        next_steps.WHY_ANSWER: screening_hint(pending=0, failed=0, has_questions=True),
        next_steps.OFFER_LETTER: _HINTS["saved"],
        next_steps.ARCHIVE_FILTERS: _HINTS["archived"],
        next_steps.AFTER_DRAFT: _DONE_HINT,
    }
    recipes = await _prompt_text() + await _prompt_text("review_jobs")

    for phrase, hint in hints.items():
        assert phrase in hint
        assert phrase in recipes


def test_archiving_offers_the_filter_that_matches_its_reason():
    """Company and level existed; a technology the job requires and a word it mentions are the
    two filters users asked for in words ('no Java jobs', 'nothing about crypto')."""
    from src.prompts import next_steps

    for case in ("the company", "level", "technology the job requires", "topic or word"):
        assert case in next_steps.ARCHIVE_FILTERS
    assert "one filter" in next_steps.ARCHIVE_FILTERS


async def test_what_the_desktop_session_got_wrong_is_said_to_the_host():
    """Block M (2026-12-18): each rule reaches the host from the recipe and, where a tool's
    result is what the host acts on, from that tool's hint too."""
    from src.prompts import next_steps
    from src.tools.ask_jobs import _hint as ask_jobs_hint
    from src.tools.build_profile import _CV_REVIEW_HINT
    from src.tools.list_jobs import _CARDS

    setup = await _prompt_text()
    review = await _prompt_text("review_jobs")

    assert "they may answer only the ones they want" in setup
    assert fragments.SUGGEST_ROLES in setup and fragments.SUGGEST_ROLES in review
    # The host never sees the CV: an empty review is not an invitation to guess.
    assert next_steps.EMPTY_CV_REVIEW in _CV_REVIEW_HINT and next_steps.EMPTY_CV_REVIEW in review
    # Several letters asked at once: one, then the next.
    assert next_steps.ONE_LETTER_AT_A_TIME in review
    # Two pages shown before deciding: the rest of both is archived.
    assert "every other card you showed since they last decided" in review
    # On a phone the bare site read as nothing.
    assert "never the site alone" in review and "never the site alone" in _CARDS
    # Copies of one opening across job boards stay (M3): the host points them out, never hides.
    assert "looks like a copy of one you showed" in _CARDS and "never hiding" in _CARDS
    # The letter stays exact; the checklist, built from fixed English phrases, is translated.
    assert "show the checklist in the user's language" in fragments.SHOW_DRAFT
    assert "exactly as returned, never reworded; show the checklist" in review
    # "to review" read as "not seen yet".
    answered = ask_jobs_hint(said=1, unanswered=0, unchecked=0)
    assert "name its list only when in_list is saved, applied or archived" in answered


async def test_the_host_knows_from_the_start_that_a_cv_never_comes_as_an_attachment():
    """The upload hint in build_profile's result comes after the host's first answer."""
    assert "a file attached to the chat never does" in server_instructions()


def test_the_profile_hints_say_where_skills_were_used_and_what_the_writing_style_is():
    from src.prompts import next_steps
    from src.tools.build_profile import COMPLETE_HINT, READY_HINT

    for hint in (READY_HINT, COMPLETE_HINT):
        assert next_steps.SKILLS_BY_ITEM in hint
        assert next_steps.WRITING_STYLE in hint


def test_offering_an_about_me_says_letters_never_use_it_whole():
    """Stored word for word read as "used word for word" (Claude Desktop, 2026-12-19)."""
    from src.prompts import next_steps
    from src.tools.draft_application import _NO_ABOUT_HINT

    assert next_steps.ABOUT_ME_USE in _NO_ABOUT_HINT
    assert next_steps.ABOUT_ME_USE in review_jobs_prompt()
    assert "never used whole" in next_steps.ABOUT_ME_USE


def test_jobs_judged_again_after_a_profile_change_are_never_called_new():
    """ "31 new jobs", then one card marked new (Claude Desktop, 2026-12-19)."""
    from src.app.screening.report import _hint as screening_hint

    assert "never call them new" in screening_hint(0, 0, False, judged_again=30)
    assert "not new" not in screening_hint(0, 0, False)
    assert "not new" not in screening_hint(3, 0, False, judged_again=30)  # only with the totals


def test_the_host_knows_what_the_about_me_is_before_any_letter():
    """Asked how the "about me" is used, a host could not tell and offered to pass it to each
    letter as feedback (Claude Desktop, 2026-12-20)."""
    from src.prompts import next_steps
    from src.tools.build_profile import COMPLETE_HINT, READY_HINT

    for text in (server_instructions(), READY_HINT, COMPLETE_HINT):
        assert next_steps.ABOUT_ME_FIELD in text and next_steps.ABOUT_ME_USE in text
    assert "never pass it to a letter as `feedback`" in next_steps.ABOUT_ME_FIELD


def test_wherever_a_fit_is_shown_the_host_says_telling_more_can_raise_it():
    """A low fit may be what the CV does not say; the host never sees the CV, so it offers to
    tell it instead of advising what to add (Claude Desktop, 2026-12-20)."""
    from src.prompts import next_steps
    from src.tools.analyze_posting import _HINT as analyze_hint
    from src.tools.build_profile import COMPLETE_HINT, READY_HINT
    from src.tools.explain_match import _HINT as explain_hint
    from src.tools.list_jobs import _CARDS

    for text in (explain_hint, analyze_hint, _CARDS, READY_HINT, COMPLETE_HINT):
        assert next_steps.FIT_FROM_CV in text
    assert review_jobs_prompt().count(next_steps.FIT_FROM_CV) == 2  # the cards and "why?"
    assert "unasked" in explain_hint and "Once per conversation" in _CARDS
    assert "never advise adding something to it" in next_steps.FIT_FROM_CV
    assert "never promise that it will" in next_steps.FIT_FROM_CV


def test_the_recipe_shows_one_page_of_cards_at_a_time():
    """ "Then the next page" read as "fetch it now": 28 cards came in one message (2026-12-20)."""
    assert "the next one comes after their answer, never in the same message" in (
        review_jobs_prompt()
    )
