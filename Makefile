.PHONY: check test-integration openapi up down fixture ingest-cic

check:
	cd backend && uv run ruff check . && uv run ruff format --check . && uv run pyright && uv run pytest

test-integration:
	cd backend && uv run pytest -m integration

openapi:
	cd backend && uv run python -m es_nl2dsl.api.export_openapi ../frontend/openapi.json

up:
	docker compose -f deploy/docker-compose.yml --env-file .env up -d --build

down:
	docker compose -f deploy/docker-compose.yml --env-file .env down

# Load the ~3000-row synthetic fixture; refuses a non-empty cic-ids2017 index.
fixture:
	docker compose -f deploy/docker-compose.yml --env-file .env --profile tools run --rm tools es-nl2dsl ingest fixture

# Load real CIC-IDS2017 CSVs placed under data/raw/, e.g. make ingest-cic CSV='data/raw/*.csv'
ingest-cic:
	@test -n "$(wildcard $(CSV))" || { echo "usage: make ingest-cic CSV='data/raw/<file>.csv' (files under data/raw/)"; exit 2; }
	docker compose -f deploy/docker-compose.yml --env-file .env --profile tools run --rm tools es-nl2dsl ingest cic $(patsubst data/%,/data/%,$(wildcard $(CSV)))
