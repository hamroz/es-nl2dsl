.PHONY: check test-integration openapi up down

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
