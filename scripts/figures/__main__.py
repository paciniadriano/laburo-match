"""`make figures [ARGS="--since 2026-12-15T10:00"]`: print the figures as Markdown.

    python -m scripts.figures [--since ISO-TIME] [--serpapi-before N]
                              [--searches-per-month 8] [--letters-per-month 8]

`--since` limits the window (a measured session: note the time before starting it, and the
SerpApi credits this command prints, to pass as `--serpapi-before`); by default the window
starts when tracing to Opik did. Opik is read only with `OPIK_API_KEY`: the server's project
as the server names it, and the terminal client's. Nothing is written and nothing is spent.
"""

import argparse
import asyncio
from datetime import UTC, datetime

import opik

from client.tracing import CLIENT_PROJECT
from evals.run_eval import RESULTS_DIR
from scripts.figures.data import OpikProject, read_database, read_eval_runs, read_opik
from scripts.figures.report import Assumptions, build_report
from src.config.settings import get_settings
from src.core.observability import setup_observability
from src.db.session import make_engine, make_session_factory

# Tracing to Opik began on 2026-12-12 (phase 7): before it, searches have no traced cost.
TRACING_STARTED = datetime(2026, 12, 12, tzinfo=UTC)


async def main(args: argparse.Namespace) -> None:
    settings = get_settings()
    since = (
        datetime.fromisoformat(args.since).replace(tzinfo=UTC) if args.since else TRACING_STARTED
    )
    engine = make_engine(settings.database_url)
    try:
        async with make_session_factory(engine)() as session:
            db = await read_database(session, since)
    finally:
        await engine.dispose()

    server_name = settings.opik_project or f"laburo-match-{settings.app_env}"
    server, client = OpikProject(server_name), OpikProject(CLIENT_PROJECT)
    if setup_observability(settings):
        reader = opik.Opik()
        server = read_opik(reader, server_name, since)
        client = read_opik(reader, CLIENT_PROJECT, since)

    assumptions = Assumptions(
        searches_per_month=args.searches_per_month,
        letters_per_month=args.letters_per_month,
        serpapi_before=args.serpapi_before,
        google_max_pages=settings.google_jobs_max_pages,
    )
    print(build_report(db, server, client, read_eval_runs(RESULTS_DIR), since, assumptions))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--since", help="UTC, e.g. 2026-12-15T10:00 (default: tracing's start)")
    parser.add_argument("--serpapi-before", type=int, help="the period's credits before")
    parser.add_argument("--searches-per-month", type=int, default=8)
    parser.add_argument("--letters-per-month", type=int, default=8)
    asyncio.run(main(parser.parse_args()))
