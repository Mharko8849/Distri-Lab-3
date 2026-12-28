PYTHON ?= python

.PHONY: prepare
prepare:
	PYTHONPATH=src $(PYTHON) -m rioabierto.node.prepare

.PHONY: run
run: prepare
	PYTHONPATH=src $(PYTHON) -m rioabierto.node.local

.PHONY: api
api: prepare
	PYTHONPATH=src $(PYTHON) -m rioabierto.node.local --keep-alive

.PHONY: check-mounts
check-mounts: check-node-n1 check-node-n2 check-node-s0 check-node-s1 check-node-s2 check-node-s3 \
              check-node-s4 check-node-s5 check-node-s6 check-node-s7 check-node-s8 check-node-s9

check-node-%:
	@docker compose exec -T $* python - $* < scripts/check_mounts.py

.PHONY: test
test:
	PYTHONPATH=src $(PYTHON) -m pytest -q tests/

.PHONY: test-integration
test-integration:
	PYTHONPATH=src $(PYTHON) -m pytest -v tests/integration/

.PHONY: test-panel
test-panel:
	node --test tests/unit/api/panel.mjs

SEED ?= 42

.PHONY: experiments security performance
experiments: security performance

security:
	PYTHONPATH=src $(PYTHON) -m experiments.security --seed $(SEED)

performance:
	PYTHONPATH=src $(PYTHON) -m experiments.performance --seed $(SEED)
