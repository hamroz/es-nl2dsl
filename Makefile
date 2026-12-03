.PHONY: check test-integration up down

check:
	cd backend && uv run ruff check . && uv run ruff format --check . && uv run pyright && uv run pytest

test-integration:
	cd backend && uv run pytest -m integration

up:
	docker compose -f deploy/docker-compose.yml --env-file .env up -d --build

down:
	docker compose -f deploy/docker-compose.yml --env-file .env down
