"""Domain errors with a stable `error_code`.

Business code raises these and knows nothing about MCP. The router layer maps them to
`ToolError` in one place, so the host always sees the same shape: a stable code to react to
and a message that says what to do next. Messages are in English; the host translates them.
"""


class DomainError(Exception):
    """Base class. Subclasses set `error_code`; `message` is shown to the host."""

    error_code: str = "INTERNAL_ERROR"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class ProfileRequiredError(DomainError):
    error_code = "PROFILE_REQUIRED"

    def __init__(self) -> None:
        super().__init__(
            "The user's profile is not set up yet. Call build_profile to set it up with them, "
            "then come back to this."
        )


class LoginRequiredError(DomainError):
    """A production call with no verified user: FastMCP answers 401 before any tool runs, so
    reaching a tool without one is a fault, never a reason to serve the local user."""

    error_code = "LOGIN_REQUIRED"

    def __init__(self) -> None:
        super().__init__(
            "This server needs the user to sign in. Tell them to reconnect it in their "
            "assistant's settings, which asks them to log in again."
        )


class UsageLimitError(DomainError):
    error_code = "USAGE_LIMIT"

    def __init__(self, what: str = "the model") -> None:
        super().__init__(
            f"The user has used today's allowance for {what} on this server. It is available "
            "again at 00:00 UTC (tell them that time in their own time zone). Meanwhile they "
            "can still list, save and archive the jobs already checked."
        )


class ServerFullError(DomainError):
    error_code = "SERVER_FULL"

    def __init__(self) -> None:
        super().__init__(
            "This server is not taking new users right now: it has all the accounts it allows. "
            "Tell the user it is a small private server, and that the person who runs it can "
            "make room."
        )


class CvUploadLimitError(UsageLimitError):
    """Shown on the upload page itself, so it speaks to the person, not to a host."""

    def __init__(self, limit: int) -> None:
        DomainError.__init__(
            self,
            f"You uploaded {limit} new CVs today, the most this server takes in a day. "
            "Try again after 00:00 UTC.",
        )


class ServicePausedError(DomainError):
    error_code = "SERVICE_PAUSED"

    def __init__(self) -> None:
        super().__init__(
            "This server reached its spending limit for today and pauses what uses the model "
            "until 00:00 UTC (tell the user that time in their own time zone). Meanwhile they "
            "can still list, save and archive the jobs already checked."
        )


class ConfirmationInvalidError(DomainError):
    error_code = "CONFIRMATION_INVALID"

    def __init__(self) -> None:
        super().__init__(
            "That code is wrong or expired, and nothing was deleted. Call delete_my_data with "
            "no code for a new one, and ask the user to type it."
        )


class RunNotFoundError(DomainError):
    error_code = "RUN_NOT_FOUND"

    def __init__(self) -> None:
        super().__init__("Run not found. Use the run_id returned by search_jobs.")


class RunExpiredError(DomainError):
    error_code = "RUN_EXPIRED"

    def __init__(self) -> None:
        super().__init__("This run expired. Call search_jobs again to start a new one.")


class JobNotFoundError(DomainError):
    error_code = "JOB_NOT_FOUND"

    def __init__(self, job_id: str = "") -> None:
        which = f" ({job_id})" if job_id else ""
        super().__init__(f"Job not found{which}. Pass the job_id from the card, not its position.")


class InvalidInputError(DomainError):
    error_code = "INVALID_INPUT"


class NotAJobPostingError(DomainError):
    error_code = "NOT_A_JOB_POSTING"

    def __init__(self) -> None:
        super().__init__(
            "The text does not look like a job posting. Paste the posting itself: title, "
            "description and requirements."
        )


class QuestionRequiredError(DomainError):
    error_code = "QUESTION_REQUIRED"

    def __init__(self) -> None:
        super().__init__("Pass the user's question about the posting in `question`.")


class JobNoLongerListedError(DomainError):
    error_code = "JOB_NO_LONGER_LISTED"

    def __init__(self) -> None:
        super().__init__(
            "This job's source no longer lists it, or could not confirm it right now, so it "
            "cannot be shown. A new search brings what is still open."
        )


class ApprovalRequiredError(DomainError):
    error_code = "APPROVAL_REQUIRED"

    def __init__(self) -> None:
        super().__init__(
            "A draft is written only for a job the user chose: save it with record_decision "
            "first (status 'saved'), once the user says they want to apply."
        )


class DraftFailedError(DomainError):
    error_code = "DRAFT_FAILED"

    def __init__(self, kept_previous: bool) -> None:
        previous = (
            " The previous draft is kept; the changes were not applied." if kept_previous else ""
        )
        super().__init__(
            f"The draft could not be written right now.{previous} Try again in a moment."
        )


class JobNotJudgedError(DomainError):
    error_code = "JOB_NOT_JUDGED"

    def __init__(self) -> None:
        super().__init__(
            "This job could not be checked against the current profile right now. "
            "Try again in a moment."
        )


class LLMOutputError(DomainError):
    error_code = "LLM_OUTPUT_INVALID"

    def __init__(self, task_name: str) -> None:
        super().__init__(
            "The model could not give a valid answer right now. Try again in a moment."
        )
        self.task_name = task_name  # for logs and spans; the user has no use for it


class LLMOutputTruncatedError(LLMOutputError):
    """The answer reached the task's output cap. Not retried: the same input would be cut again,
    and paying twice for it is what the cap exists to prevent."""


class LLMInputRefusedError(LLMOutputError):
    """The provider refused the input itself as a possible policy violation (OpenAI's
    `invalid_prompt`): a posting written to look like orders to a model can trigger it, and the
    provider's check does not always answer the same. Not retried here; a screening round
    retries a failed job once, in a later round."""

    error_code = "LLM_INPUT_REFUSED"

    def __init__(self, task_name: str) -> None:
        DomainError.__init__(
            self,
            "The model provider refused this text, likely because part of it reads like "
            "instructions to a model. Paste only the posting itself, with nothing added.",
        )
        self.task_name = task_name


class BudgetExceededError(DomainError):
    error_code = "BUDGET_EXCEEDED"

    def __init__(self, limit_usd: float) -> None:
        super().__init__(f"The budget of ${limit_usd:.2f} is spent. Raise it with --budget.")


class UnknownModelPriceError(DomainError):
    error_code = "UNKNOWN_MODEL_PRICE"

    def __init__(self, model: str) -> None:
        super().__init__(
            f"No price for model {model!r} in core/usage.py. Add it from the current OpenAI "
            "pricing page: a budget cannot be enforced without a price."
        )


class CvRejectedError(DomainError):
    """A CV upload the server will not read. Subclasses say why, and what the user can do."""

    error_code = "CV_REJECTED"


class CvNotPdfError(CvRejectedError):
    error_code = "CV_NOT_PDF"

    def __init__(self) -> None:
        super().__init__("The file is not a PDF. Export the CV as PDF and upload it again.")


class CvTooLargeError(CvRejectedError):
    error_code = "CV_TOO_LARGE"

    def __init__(self, max_mb: int) -> None:
        super().__init__(f"The PDF is larger than {max_mb} MB. Export a lighter version.")


class CvTooManyPagesError(CvRejectedError):
    error_code = "CV_TOO_MANY_PAGES"

    def __init__(self, max_pages: int) -> None:
        super().__init__(f"The CV has more than {max_pages} pages. Upload a shorter version.")


class CvParseFailedError(CvRejectedError):
    error_code = "CV_PARSE_FAILED"

    def __init__(self) -> None:
        super().__init__(
            "The PDF could not be read (it is damaged or too complex). "
            "Export it again from the original document and upload it."
        )


class CvScannedError(CvRejectedError):
    error_code = "CV_SCANNED"

    def __init__(self) -> None:
        super().__init__(
            "The PDF has no text, only images (a scan or a photo). "
            "Upload a PDF exported from a text editor or CV builder."
        )


class CvUnreadableError(CvRejectedError):
    error_code = "CV_UNREADABLE"

    def __init__(self) -> None:
        super().__init__(
            "The PDF text comes out garbled (its fonts do not map to real characters). "
            "Export it again with standard fonts, or print it to PDF, and upload it."
        )


class UploadNotConfiguredError(DomainError):
    """The server has no secret to sign upload links with: a setup problem, not the user's."""

    error_code = "UPLOAD_NOT_CONFIGURED"

    def __init__(self) -> None:
        super().__init__(
            "This server is not set up to receive CVs yet. Tell the user to let whoever runs "
            "it know (its UPLOAD_SIGNING_SECRET setting is empty)."
        )


class UploadLinkInvalidError(DomainError):
    """The token was not signed by this server, was altered, or is for another purpose."""

    error_code = "UPLOAD_LINK_INVALID"

    def __init__(self) -> None:
        super().__init__("This upload link is not valid. Ask your assistant for a new one.")


class UploadLinkExpiredError(DomainError):
    """The token is authentic but too old."""

    error_code = "UPLOAD_LINK_EXPIRED"

    def __init__(self) -> None:
        super().__init__("This upload link expired. Ask your assistant for a new one.")


class ProfileChangedError(DomainError):
    error_code = "PROFILE_CHANGED"

    def __init__(self) -> None:
        super().__init__(
            "The profile changed since this change was read. Call update_profile again with "
            "the user's whole answer to get a fresh preview."
        )


class NoPendingChangeError(DomainError):
    error_code = "NO_PENDING_CHANGE"

    def __init__(self) -> None:
        super().__init__(
            "There is no pending change with this change_id: it was replaced by a newer "
            "preview, already applied, or expired. Call update_profile with the user's answer "
            "to get a new preview."
        )
