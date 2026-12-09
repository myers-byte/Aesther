SHELL := /bin/bash
.PHONY: test api vm-disk vm-run verify
test:
	python3 -m pytest -q
api:
	python3 -m aether.api
vm-disk:
	mkdir -p build && qemu-img create -f qcow2 build/aether-guest.qcow2 16G
vm-run:
	scripts/run-vm.sh
verify:
	python3 -m compileall -q src tests && bash -n scripts/*.sh && make test
