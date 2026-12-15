"""Who is calling, and the signed links that carry that identity outside an MCP session.

In production every MCP request carries a token Descope issued, already verified by FastMCP
before any tool runs; its `sub` names the user. Locally there is no auth and every call is the
single local user. The CV upload page runs in the user's
browser, which has no MCP session, so `build_profile` hands out a short-lived link whose token
says which user it belongs to. The token is signed with HMAC: only the server knows the secret,
so nobody can mint a token for another user or extend one that expired.
"""

import base64
import hashlib
import hmac
import json
from datetime import datetime, timedelta
from uuid import UUID

from fastmcp.server.dependencies import get_access_token

from src.core.errors import UploadLinkExpiredError, UploadLinkInvalidError

LOCAL_SUBJECT = "local"

UPLOAD_PURPOSE = "cv_upload"
UPLOAD_LINK_TTL = timedelta(minutes=15)


def current_subject() -> str | None:
    """The caller's identity as the auth provider names it (`users.external_id`): the `sub` of
    the verified token, None when the request carries no token. Nothing else in the code knows
    how a caller is identified; whether None may mean the local user is the caller's call."""
    token = get_access_token()
    subject = token.claims.get("sub") if token is not None else None
    return subject if isinstance(subject, str) and subject else None


def current_email() -> str | None:
    """The email the caller logged in with, when the token carries an `email` claim."""
    token = get_access_token()
    email = token.claims.get("email") if token is not None else None
    return email.strip() if isinstance(email, str) and "@" in email else None


def user_hash(subject: str, secret: str) -> str:
    """How a user appears in traces: an HMAC of their subject, never the subject itself.

    The same user always gets the same hash, so their traces can be followed, while only the
    server's secret can link it back to an account (a plain hash of an email can be reversed by
    hashing guesses). The purpose prefix keeps it from ever equalling an upload signature."""
    digest = hmac.new(secret.encode(), f"trace_user:{subject}".encode(), hashlib.sha256)
    return digest.hexdigest()[:16]


DELETION_WINDOW = timedelta(minutes=10)
_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O or 1/I: the user types it


def deletion_code(user_id: UUID, secret: str, now: datetime) -> str:
    """The code that confirms deleting `user_id`'s data, for the current 10-minute window.

    No posting can carry it: it does not exist until the first call asks for it, it is the
    user's alone, and it expires. Derived with HMAC from the server's secret, so nothing is
    stored between the two calls."""
    return _deletion_code(user_id, secret, int(now.timestamp() // DELETION_WINDOW.total_seconds()))


def deletion_code_is_valid(code: str, user_id: UUID, secret: str, now: datetime) -> bool:
    """The current window's code or the previous one's: one asked just before a window ends
    still works for at least 10 minutes."""
    window = int(now.timestamp() // DELETION_WINDOW.total_seconds())
    given = code.strip().upper()
    return any(
        hmac.compare_digest(given, _deletion_code(user_id, secret, w)) for w in (window, window - 1)
    )


def _deletion_code(user_id: UUID, secret: str, window: int) -> str:
    digest = hmac.new(
        secret.encode(), f"delete_account:{user_id}:{window}".encode(), hashlib.sha256
    )
    return "".join(_CODE_ALPHABET[byte % len(_CODE_ALPHABET)] for byte in digest.digest()[:6])


def sign_upload_token(user_id: UUID, secret: str, now: datetime) -> str:
    """A token that lets its holder upload a CV for `user_id` until `now + UPLOAD_LINK_TTL`."""
    expires = int((now + UPLOAD_LINK_TTL).timestamp())
    payload = json.dumps(
        {"sub": str(user_id), "exp": expires, "purpose": UPLOAD_PURPOSE}, separators=(",", ":")
    ).encode()
    body = _b64encode(payload)
    return f"{body}.{_b64encode(_signature(body, secret))}"


def upload_url(public_base_url: str, token: str) -> str:
    """The link `build_profile` hands out. The token rides in the fragment (after `#`), which
    browsers never send to the server: it stays out of access logs and `Referer` headers, and
    the page's script passes it in a header instead."""
    return f"{public_base_url.rstrip('/')}/upload#t={token}"


def verify_upload_token(token: str, secret: str, now: datetime) -> UUID:
    """The user the token belongs to. The signature is checked before anything is read."""
    body, _, signature = token.partition(".")
    try:
        given = _b64decode(signature)
    except ValueError as error:
        raise UploadLinkInvalidError() from error
    # compare_digest takes the same time wherever the bytes differ, so response timing tells
    # an attacker nothing about how much of a forged signature was right.
    if not body or not hmac.compare_digest(given, _signature(body, secret)):
        raise UploadLinkInvalidError()

    claims = json.loads(_b64decode(body))
    if claims.get("purpose") != UPLOAD_PURPOSE:
        raise UploadLinkInvalidError()
    if now.timestamp() >= claims["exp"]:
        raise UploadLinkExpiredError()
    return UUID(claims["sub"])


def _signature(body: str, secret: str) -> bytes:
    if not secret:
        raise ValueError("UPLOAD_SIGNING_SECRET is empty: refusing to sign or verify links")
    return hmac.new(secret.encode(), body.encode(), hashlib.sha256).digest()


def _b64encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _b64decode(text: str) -> bytes:
    """URL-safe base64 without padding; any other character is an error, never ignored."""
    try:
        padded = text + "=" * (-len(text) % 4)
        return base64.b64decode(padded, altchars=b"-_", validate=True)
    except (ValueError, TypeError) as error:
        raise ValueError("not base64url") from error
