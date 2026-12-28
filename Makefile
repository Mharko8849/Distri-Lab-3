PYTHON ?= python

.PHONY: test
test:
	PYTHONPATH=src $(PYTHON) -m pytest -q tests/

.PHONY: experiments
experiments:
	PYTHONPATH=src $(PYTHON) -m experiments.security --seed 42
