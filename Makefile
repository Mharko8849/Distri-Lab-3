PYTHON ?= python

.PHONY: prepare
prepare:
	PYTHONPATH=src $(PYTHON) -m rioabierto.node.prepare

.PHONY: test
test:
	PYTHONPATH=src $(PYTHON) -m pytest -q tests/

.PHONY: experiments
experiments:
	PYTHONPATH=src $(PYTHON) -m experiments.security --seed 42
