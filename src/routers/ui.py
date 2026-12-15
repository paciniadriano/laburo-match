"""Custom HTTP routes for people, not MCP hosts: the CV upload page.

The token travels in the URL fragment, which the browser keeps to itself; the page's script
sends it in the `X-Upload-Token` header. The PDF is the raw request body, read in chunks and cut
off past the size cap, so a huge file is never held whole and nothing touches the disk (a
multipart parser would spool large parts to a temporary file).
"""

import logging
import secrets
from collections.abc import Callable
from pathlib import Path

from fastmcp import FastMCP
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse

from src.config.constants import CV_MAX_BYTES
from src.core import clock
from src.core.errors import CvRejectedError, CvTooLargeError, DomainError
from src.routers.context import AppState, pay_for_upload
from src.tools.upload_cv import read_uploaded_cv, upload_cv_tool

logger = logging.getLogger(__name__)

UPLOAD_PAGE = Path(__file__).resolve().parents[1] / "ui" / "upload.html"
TOKEN_HEADER = "x-upload-token"

# A broken link and a rejected file need different words, and the browser needs a status.
STATUS_BY_CODE = {
    "UPLOAD_LINK_INVALID": 401,
    "UPLOAD_LINK_EXPIRED": 401,
    "CV_TOO_LARGE": 413,
    "USAGE_LIMIT": 429,
}

StateGetter = Callable[[], AppState | None]


def register_ui_routes(mcp: FastMCP, get_state: StateGetter) -> None:
    page = UPLOAD_PAGE.read_text(encoding="utf-8")  # read once, at startup

    @mcp.custom_route("/upload", methods=["GET"])
    async def upload_page(_: Request) -> HTMLResponse:
        nonce = secrets.token_urlsafe(16)
        return HTMLResponse(page.replace("__NONCE__", nonce), headers=_page_headers(nonce))

    @mcp.custom_route("/upload", methods=["POST"])
    async def upload_cv(request: Request) -> JSONResponse:
        state = get_state()
        if state is None:
            return _error(503, "NOT_READY", "The server is starting. Try again in a moment.")
        try:
            content = await _read_capped_body(request)
            async with state.sessions() as session:
                stored = await upload_cv_tool(
                    session,
                    state.settings,
                    request.headers.get(TOKEN_HEADER, ""),
                    content,
                    clock.now(),
                )
                await pay_for_upload(state, session, stored)
                await session.commit()
        except DomainError as error:
            status = STATUS_BY_CODE.get(
                error.error_code, 422 if isinstance(error, CvRejectedError) else 400
            )
            return _error(status, error.error_code, error.message)
        except Exception:
            logger.exception("CV upload failed")
            return _error(500, "INTERNAL_ERROR", "The upload failed. Try again in a moment.")

        # A CV read before costs nothing here: its stored reading is kept.
        read = await read_uploaded_cv(state.sessions, stored.user_id)

        received = (
            "This CV was already uploaded."
            if stored.unchanged
            else f"CV received ({stored.page_count} pages)."
        )
        outcome = "It has been read." if read is not None else "It will be read in the chat."
        back = "Go back to your assistant and say it is uploaded."
        return JSONResponse(
            {
                "status": "unchanged" if stored.unchanged else "stored",
                "read": read is not None,
                "message": f"{received} {outcome} {back}",
            }
        )


async def _read_capped_body(request: Request) -> bytes:
    """The body, refused as soon as it passes the cap (declared size first, then real bytes)."""
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > CV_MAX_BYTES:
        raise CvTooLargeError(CV_MAX_BYTES // (1024 * 1024))
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > CV_MAX_BYTES:
            raise CvTooLargeError(CV_MAX_BYTES // (1024 * 1024))
    return bytes(body)


def _page_headers(nonce: str) -> dict[str, str]:
    """The page may run only its own script and talk only to this server."""
    csp = (
        "default-src 'none'; "
        f"script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; "
        "connect-src 'self'; form-action 'none'; frame-ancestors 'none'; base-uri 'none'"
    )
    return {
        "Content-Security-Policy": csp,
        "Referrer-Policy": "no-referrer",
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
    }


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"error_code": code, "message": message}, status_code=status)
