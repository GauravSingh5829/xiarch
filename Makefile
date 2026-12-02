.PHONY: install test lint run

PYTHON ?= python

install:
	$(PYTHON) -m pip install -e ".[dev]"

test:
	$(PYTHON) -m pytest

lint:
	$(PYTHON) -m ruff check .

run:
	$(PYTHON) -m auditor "Audit https://github.com/owner/repo and suggest fixes" --verbose
