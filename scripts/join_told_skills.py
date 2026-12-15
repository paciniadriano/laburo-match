"""Join the skills a user told more than once, as `update_profile` now does when they tell one
again: `uv run python -m scripts.join_told_skills [--user SUBJECT] [--apply]`.

A one-off cleanup of profiles made before that rule. Without `--apply` it only shows what it
would join and writes nothing. With it, the rows are joined in one transaction and the profile
version is bumped, like every evidence write, so a pending preview can no longer apply.
"""

import argparse
import asyncio

from sqlalchemy import select

from src.app.profile.merge import Joined, join_told_duplicates
from src.app.profile.store import active_evidence, bump_profile_version
from src.config.settings import get_settings
from src.db.models import User
from src.db.session import make_engine, make_session_factory


def describe(joined: Joined) -> str:
    kept = joined.kept
    absorbed = ", ".join(row.label for row in joined.absorbed)
    statements = len(kept.quote.splitlines())
    return (
        f"{kept.name}: {kept.label} absorbs {absorbed} -> rests on {kept.based_on or 'nothing'}, "
        f"{kept.strength}, {statements} statements"
    )


async def main(subject: str, apply: bool) -> None:
    settings = get_settings()
    engine = make_engine(settings.database_url)
    try:
        async with make_session_factory(engine)() as session:
            user_id = await session.scalar(select(User.id).where(User.external_id == subject))
            if user_id is None:
                print(f"No user '{subject}'.")
                return
            joined = join_told_duplicates(await active_evidence(session, user_id))
            for group in joined:
                print(describe(group))
            if not joined:
                print("Nothing to join.")
            elif apply:
                await bump_profile_version(session, user_id)
                await session.commit()
                print(f"Joined {len(joined)} skills.")
            else:
                await session.rollback()
                print("Dry run: nothing written. Run again with --apply to join them.")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--user", default="local", help="the user's subject (default: local)")
    parser.add_argument("--apply", action="store_true", help="write the joins")
    args = parser.parse_args()
    asyncio.run(main(args.user, args.apply))
