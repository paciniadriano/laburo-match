"""`delete_my_data`: everything the user stored here, deleted, after a code they type.

Read it as the steps of the tool. Two calls, like `update_profile`'s preview and apply: the
first deletes nothing and returns a code; the second deletes with it. A posting cannot carry
the code (it does not exist before the first call, and expires), and the host asks the user
before a destructive tool runs.
"""

from uuid import UUID

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.app.account.deletion import delete_user, draft_threads, stored_counts
from src.app.profile.store import existing_user_id
from src.config.settings import Settings
from src.core import clock
from src.core.errors import ConfirmationInvalidError
from src.core.security import deletion_code, deletion_code_is_valid
from src.models.account import DeleteMyDataResult

_CONFIRM_HINT = (
    "Nothing is deleted yet. Show the user what would be deleted, in a short list, and that "
    "it cannot be undone. Give them the code and ask them to type it themselves if they want "
    "to go ahead; call delete_my_data again only with the code they typed, never on your own."
)
_DELETED_HINT = (
    "Tell the user their data is deleted from this server. Their login account with the "
    "sign-in provider is separate: signing in again starts an empty profile."
)
_NOTHING_HINT = "Tell the user this server stores nothing of theirs."


async def delete_my_data_tool(
    sessions: async_sessionmaker[AsyncSession],
    settings: Settings,
    checkpointer: AsyncPostgresSaver,
    subject: str,
    code: str = "",
) -> DeleteMyDataResult:
    now = clock.now()
    secret = settings.upload_signing_secret.get_secret_value()

    # 1. An account that does not exist has nothing to delete.
    async with sessions() as session:
        user_id: UUID | None = await existing_user_id(session, subject)
        if user_id is None:
            return DeleteMyDataResult(status="nothing_stored", next_step_hint=_NOTHING_HINT)
        stored = await stored_counts(session, user_id)
        threads = await draft_threads(session, user_id)

    # 2. Without a code, say what would go and give the code; with a wrong one, delete nothing.
    if not code.strip():
        return DeleteMyDataResult(
            status="confirm",
            code=deletion_code(user_id, secret, now),
            stored=stored,
            next_step_hint=_CONFIRM_HINT,
        )
    if not deletion_code_is_valid(code, user_id, secret, now):
        raise ConfirmationInvalidError()

    # 3. The draft threads first (no foreign key reaches them), then the account and every
    #    row that hangs from it, in one transaction. Done again, it finds nothing left.
    for thread in threads:
        await checkpointer.adelete_thread(thread)
    async with sessions() as session:
        await delete_user(session, user_id)
        await session.commit()
    return DeleteMyDataResult(status="deleted", stored=stored, next_step_hint=_DELETED_HINT)
