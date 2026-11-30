"""What the Google Jobs recording script lets into the repository."""

import json

from scripts.record_google_jobs import scrubbed

KEY = "secret-key-123"


def _payload() -> dict[str, object]:
    return {
        "search_metadata": {"id": "abc", "json_endpoint": f"https://serpapi.com/x?api_key={KEY}"},
        "jobs_results": [{"title": "Dev", "description": f"mail me at someone@corp.io {KEY}"}],
        "serpapi_pagination": {
            "next_page_token": "Ab1" * 40,
            "next": "https://serpapi.com/search.json?next_page_token=" + "Ab1" * 40 + "&q=x",
        },
    }


def test_the_request_metadata_the_key_and_contact_data_never_reach_the_repo():
    text = scrubbed(_payload(), KEY)

    assert "search_metadata" not in text
    assert KEY not in text
    assert "someone@corp.io" not in text


def test_pagination_cursors_are_placeholders_because_they_are_useless_offline():
    text = scrubbed(_payload(), KEY)
    pagination = json.loads(text)["serpapi_pagination"]

    assert "Ab1Ab1" not in text  # gitleaks reads a cursor as an API key
    assert pagination["next_page_token"] == "NEXT_PAGE_TOKEN"
    assert "next_page_token=NEXT_PAGE_TOKEN" in pagination["next"]
