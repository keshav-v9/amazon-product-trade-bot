# Research pipeline. Raw data lives in data/ (gitignored). Research only — not investment advice.
PY ?= .venv/bin/python
RT ?= .venv/bin/rt

.PHONY: setup lint test pilot all weekly dashboard download

setup:            ## create venv and install
	uv venv --python 3.12 .venv && uv pip install -e ".[dev]"

download:         ## McAuley Amazon Reviews 2023 (~50 GB, resumable)
	scripts/download_mcauley.sh 2026-11-27

lint:
	.venv/bin/ruff check src tests && .venv/bin/ruff format --check src tests

test:
	.venv/bin/pytest

pilot:            ## Logitech end to end (assumes products/collect/sample have run)
	$(RT) pilot

all:              ## every phase, full basket
	$(RT) all

weekly:
	$(PY) scripts/weekly_update.py

dashboard:
	$(RT) dashboard
