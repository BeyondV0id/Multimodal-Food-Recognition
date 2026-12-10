.PHONY: check

check:
	python -m ruff check app tests
	python -m ruff format --check app tests
	python -m mypy app/core app/api
	python -m pytest tests/unit -q
	python -m pytest tests/integration -q
	python -m app.rag.validate_kb
