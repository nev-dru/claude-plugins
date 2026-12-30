.PHONY: build setup lint test retrieval-report schema player-test record

PY := uv run python

build:
	uv sync --locked
	npm ci --no-audit --no-fund
	$(MAKE) setup

setup:  ## what the first run of an installed plugin does
	bin/explain-this --version

lint:
	uv run ruff check .
	uv run ruff format --check .
	uv run pyright
	uv run xenon --max-absolute B --max-modules B --max-average A explain_this
	@out="$$(uv run radon mi -n B explain_this)"; if [ -n "$$out" ]; then echo "$$out"; echo "maintainability below B"; exit 1; fi
	uv run vulture
	npx --no-install eslint player
	sh scripts/check_generated.sh

test: setup
	uv run pytest

schema:
	$(PY) explain.py schema --out schema

retrieval-report: setup
	$(PY) -m tests.retrieval_report

player-test:
	node --test player/tests/*.test.cjs

record:  ## live: re-record the pipeline replay answers (spends model calls)
	$(PY) -m tests.record
