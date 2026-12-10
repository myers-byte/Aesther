SHELL := /bin/bash
PYTHON ?= python3
.PHONY: test api vm-disk vm-run preflight verify sbom clean
test:
	$(PYTHON) -m pytest -q
api:
	PYTHONPATH=src $(PYTHON) -m aether.api
vm-disk:
	mkdir -p build
	qemu-img create -f qcow2 build/aether-guest.qcow2 16G
vm-run:
	AETHER_ACCEL=$(if $(ACCEL),$(ACCEL),auto) scripts/run-vm.sh
preflight:
	bash scripts/aether-preflight.sh
sbom:
	bash scripts/supply-chain-audit.sh
verify:
	$(PYTHON) -m compileall -q src tests
	bash -n scripts/*.sh os/build-os.sh
	$(PYTHON) -m pytest -q
clean:
	rm -rf .pytest_cache build/__pycache__ src/aether/__pycache__ tests/__pycache__
