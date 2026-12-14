# Daily commands. Targets are added as the pieces they run are built.
DATASET ?= eligibility

.PHONY: setup db psql up down dev client eval eval-test record-fixtures record-google-jobs update-geonames migrate seed test test-fast lint format

setup:  ## Install dependencies exactly as locked and enable the git hooks
	uv sync --frozen
	uv run pre-commit install

db:  ## Start only Postgres (databases `laburo` and `laburo_test`)
	docker compose up -d --wait db

psql:  ## Open a SQL prompt on the dev database (type \q to leave)
	docker compose exec db psql -U laburo -d laburo

up:  ## Build and start Postgres + the MCP server in Docker (waits until healthy)
	docker compose up -d --build --wait

down:  ## Stop the containers (the database volume is kept)
	docker compose down

dev:  ## Run the MCP server locally over HTTP on localhost:8000 (needs `make db` and `make migrate`)
	uv run python -m src.main

client:  ## Terminal chat over the running server (needs `make up` or `make dev`)
	uv run python -m client.main

eval:  ## Eval on the dev split: make eval DATASET=eligibility|matching|ask_posting|profile_build|drafts|letters (costs real money; $0.50 cap, see --budget)
	uv run python -m evals.run_eval --dataset $(DATASET) --split dev $(ARGS)

eval-test:  ## Same on the held-out test split. Milestones only: never tune on it
	uv run python -m evals.run_eval --dataset $(DATASET) --split test $(ARGS)

record-fixtures:  ## Record Get on Board tech categories not recorded yet as scrubbed fixtures (free, manual only)
	uv run python -m scripts.record_fixtures

record-google-jobs:  ## Record a few real Google Jobs searches as scrubbed fixtures (SPENDS SerpApi searches, manual only)
	uv run python -m scripts.record_google_jobs

update-geonames:  ## Download GeoNames and rewrite the pinned snapshot in data/geonames (420 MB download, manual only)
	uv run python -m scripts.update_geonames

figures:  ## Print the evaluation report's figures from the dev DB, Opik and the eval runs (free, read-only; ARGS="--since 2026-12-15T10:00")
	uv run python -m scripts.figures $(ARGS)

migrate:  ## Apply migrations and load the GeoNames snapshot if it changed (same routine as container start)
	uv run python -m src.db.startup

seed:  ## Load the fictional sample profile into the dev database (idempotent)
	uv run python -m scripts.seed_profile

test:  ## All tests on the laburo_test database ($0, no keys)
	uv run pytest

test-fast:  ## Tests that need no database
	uv run pytest tests/unit

lint:  ## ruff + pyright
	uv run ruff check .
	uv run ruff format --check .
	uv run pyright

format:  ## Apply ruff formatting and safe fixes
	uv run ruff check --fix .
	uv run ruff format .
