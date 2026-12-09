SHELL := /bin/bash
PYTHON ?= python3
.PHONY: help install test api vm-disk vm-run verify host-check os meta gaming clean
help:
	@echo "AETHER-VM Ω³: install test api vm-disk vm-run verify host-check os meta gaming"
install:
	$(PYTHON) -m pip install -e '.[dev]'
test:
	$(PYTHON) -m pytest -q
api:
	$(PYTHON) -m aether.api
vm-disk:
	mkdir -p build && qemu-img create -f qcow2 build/aether-guest.qcow2 16G
vm-run:
	scripts/run-vm.sh
host-check:
	scripts/verify-platform.sh
os:
	./os/build-os.sh
meta:
	scripts/meta-agent.sh
gaming:
	scripts/gaming-mode.sh
verify:
	$(PYTHON) -m compileall -q src tests
	bash -n scripts/*.sh os/build-os.sh
	$(PYTHON) -m pytest -q
clean:
	rm -rf .pytest_cache build/__pycache__ src/aether/__pycache__ tests/__pycache__
