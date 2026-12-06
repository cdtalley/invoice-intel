.PHONY: install test lint eval sample

install:
	pip install -e ".[dev]"

test:
	pytest

lint:
	ruff check . && ruff format --check .

eval:
	python -m invoice_intel eval --out docs --sweep 1 2 3

sample:
	python examples/make_sample.py
