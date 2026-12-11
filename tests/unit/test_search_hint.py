"""What `search_jobs` tells the host to do next."""

from src.app.search.hint import search_next_step


def test_a_search_with_nothing_new_shows_the_jobs_the_user_has_instead_of_asking():
    # Found in the phase 6 demo: "No new jobs" alone made the host ask whether to show them.
    assert "call list_jobs now" in search_next_step(0, 0)


def test_a_search_with_new_jobs_sends_them_to_screening():
    assert search_next_step(3, 0).startswith("Call screen_batch with this run_id")
