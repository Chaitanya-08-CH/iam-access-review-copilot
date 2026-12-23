.PHONY: demo stop reset setup check test audit

demo: .env  ## Start the app at http://localhost:8000
	docker compose up --build --detach --wait web
	docker compose exec --no-TTY web python -m app.commands seed-demo --if-empty
	@echo "Ready: http://localhost:8000"

stop:  ## Stop the app and keep its data
	docker compose down

reset:  ## Stop the app and delete its demo data
	docker compose down --volumes

.env:
	@umask 077; for name in SECRET_KEY OWNER_DB_PASSWORD APP_DB_PASSWORD; do \
	  echo "$$name=$$(openssl rand -hex 32)"; done > .env

setup:  ## Install development tools
	uv sync

check:  ## Lint, formatting and types
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy

test:  ## Needs TEST_DATABASE_URL, see README.md
	uv run pytest

audit:  ## Known vulnerabilities in dependencies
	uv export --frozen --no-dev --no-emit-project --format requirements-txt --output-file /tmp/requirements.txt >/dev/null
	uv run pip-audit --requirement /tmp/requirements.txt --disable-pip
