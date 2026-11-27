import base64
import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from src.core.errors import UploadLinkExpiredError, UploadLinkInvalidError
from src.core.security import sign_upload_token, upload_url, verify_upload_token

SECRET = "test-secret"
NOW = datetime(2026, 11, 27, 10, 0, tzinfo=UTC)
USER = uuid4()


def _with_claims(token: str, **claims: object) -> str:
    """The same signature over a different payload: what a tampering attacker can produce."""
    body, signature = token.split(".")
    payload = json.loads(base64.urlsafe_b64decode(body + "=="))
    altered = base64.urlsafe_b64encode(json.dumps({**payload, **claims}).encode()).rstrip(b"=")
    return f"{altered.decode()}.{signature}"


def test_a_fresh_token_names_its_user():
    token = sign_upload_token(USER, SECRET, NOW)
    assert verify_upload_token(token, SECRET, NOW + timedelta(minutes=14)) == USER


def test_a_token_expires_after_15_minutes():
    token = sign_upload_token(USER, SECRET, NOW)
    with pytest.raises(UploadLinkExpiredError):
        verify_upload_token(token, SECRET, NOW + timedelta(minutes=15))


def test_a_token_signed_with_another_secret_is_rejected():
    token = sign_upload_token(USER, "someone-elses-secret", NOW)
    with pytest.raises(UploadLinkInvalidError):
        verify_upload_token(token, SECRET, NOW)


@pytest.mark.parametrize(
    "claims",
    [{"sub": str(uuid4())}, {"exp": 4102444800}, {"purpose": "something_else"}],
    ids=["other-user", "longer-expiry", "other-purpose"],
)
def test_changing_any_claim_breaks_the_signature(claims: dict[str, object]):
    token = _with_claims(sign_upload_token(USER, SECRET, NOW), **claims)
    with pytest.raises(UploadLinkInvalidError):
        verify_upload_token(token, SECRET, NOW)


@pytest.mark.parametrize("token", ["", "no-dot", ".", "abc.", ".abc", "abc.not*base64"])
def test_malformed_tokens_are_rejected(token: str):
    with pytest.raises(UploadLinkInvalidError):
        verify_upload_token(token, SECRET, NOW)


def test_an_empty_secret_never_signs():
    with pytest.raises(ValueError, match="UPLOAD_SIGNING_SECRET"):
        sign_upload_token(USER, "", NOW)


def test_characters_outside_base64url_are_an_error_not_skipped():
    from src.core.security import _b64decode  # pyright: ignore[reportPrivateUsage]

    with pytest.raises(ValueError):
        _b64decode("ab*c")
    assert _b64decode("YWJj") == b"abc"


def test_the_link_carries_the_token_in_the_fragment_never_sent_to_the_server():
    assert (
        upload_url("http://localhost:8000/", "abc.def") == "http://localhost:8000/upload#t=abc.def"
    )
