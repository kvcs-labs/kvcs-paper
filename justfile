# kvcs-paper quality gates. Run via `just check`, never bare tool invocations.
set shell := ["bash", "-euo", "pipefail", "-c"]

check: lint-md lint-py test-py

lint-md:
    markdownlint-cli2 --config .markdownlint-cli2.jsonc

lint-py:
    uv run --frozen ruff check src tests tools
    uv run --frozen ruff format --check src tests tools

test-py:
    uv run --frozen pytest -q

lock:
    uv lock

format-py:
    uv run --frozen ruff format src tests tools
