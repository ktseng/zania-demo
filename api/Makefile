.PHONY: check audit evaluate run

REPORT ?= data/ot-onetrust-certification-automation-2025-soc2-type-2-report.pdf

check:
	uv run --locked ruff check
	uv run --locked ruff format --check
	uv pip check
	npx --yes --package pyright@1.1.414 pyright
	uv run --locked pytest -q -W error

audit:
	uv audit --locked

evaluate:
	uv run --locked python evaluate.py "$(REPORT)"

run:
	uv run --locked --env-file .env uvicorn app.main:app --reload --port 8000 --no-access-log --timeout-graceful-shutdown 60
