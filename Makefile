SHELL := /bin/bash
PYTHON ?= python3
.PHONY: help install test api vm-disk vm-run vm-multiarch boot-test-buildroot desktop-image sbom platform-runtime cgroup-run model-verify vm-snapshot-list vm-snapshot-create vm-snapshot-restore verify host-check os meta meta-once gaming gaming-vm rt-bench compose-up compose-agents compose-ai compose-workers compose-gpu-workers compose-gpu-nvidia compose-observability compose-config compose-down k3s-bootstrap k8s-deploy virtctl-install kubevirt-install kubevirt-guest kubevirt-verify clean
help:
	@echo "AETHER-VM Ω³: install test api vm-disk vm-run vm-multiarch boot-test-buildroot desktop-image sbom vm-snapshot-list vm-snapshot-create vm-snapshot-restore verify host-check os meta meta-once gaming gaming-vm rt-bench compose-up compose-agents compose-ai compose-workers compose-gpu-workers compose-gpu-nvidia compose-observability compose-config compose-down k3s-bootstrap k8s-deploy virtctl-install kubevirt-install kubevirt-guest kubevirt-verify"
install:
	$(PYTHON) -m pip install -e '.[dev]'
test:
	$(PYTHON) -m pytest -q
api:
	$(PYTHON) -m aether.api
vm-disk:
	mkdir -p build && qemu-img create -f qcow2 build/aether-guest.qcow2 16G
vm-run:
	bash scripts/run-vm.sh
vm-multiarch:
	bash scripts/run-multiarch-vm.sh
vm-snapshot-list:
	bash scripts/vm-snapshot.sh list
vm-snapshot-create:
	@test -n "$(NAME)" || (echo 'Usage: make vm-snapshot-create NAME=before-upgrade' >&2; exit 2)
	bash scripts/vm-snapshot.sh create "$(NAME)"
vm-snapshot-restore:
	@test -n "$(NAME)" || (echo 'Usage: make vm-snapshot-restore NAME=before-upgrade' >&2; exit 2)
	bash scripts/vm-snapshot.sh restore "$(NAME)" "RESTORE:$(NAME)"
host-check:
	bash scripts/verify-platform.sh
os:
	./os/build-os.sh
	$(PYTHON) scripts/boot-test-buildroot.py
boot-test-buildroot:
	$(PYTHON) scripts/boot-test-buildroot.py
desktop-image:
	sudo bash os/debian-live/build.sh
sbom:
	bash scripts/supply-chain-audit.sh
meta:
	$(PYTHON) scripts/meta-agent.py
meta-once:
	$(PYTHON) scripts/meta-agent.py --once
gaming:
	bash scripts/gaming-mode.sh
gaming-vm:
	bash scripts/gaming-vm.sh
rt-bench:
	sudo bash scripts/rt-hardware-test.sh
compose-config:
	docker compose config --quiet
compose-up:
	docker compose up -d --build control-center

compose-agents:
	docker compose -f compose.yaml -f compose.hardening.yaml --profile agents up -d --build
compose-ai:
	docker compose -f compose.yaml -f compose.hardening.yaml --profile ai-cpu up -d
compose-workers:
	docker compose -f compose.yaml -f compose.hardening.yaml --profile workers up -d --build
compose-gpu-workers:
	docker compose -f compose.yaml -f compose.hardening.yaml --profile workers-gpu up -d --build
compose-gpu-nvidia:
	docker compose -f compose.yaml -f compose.hardening.yaml -f compose.gpu-nvidia.yaml --profile workers-gpu up -d --build control-center nats gpu-worker
compose-observability:
	docker compose --profile observability up -d
compose-down:
	docker compose down
k3s-bootstrap:
	bash scripts/k3s-bootstrap.sh
k8s-deploy:
	bash scripts/k8s-deploy.sh
virtctl-install:
	bash scripts/install-virtctl.sh
kubevirt-install:
	bash scripts/kubevirt-install.sh
kubevirt-guest:
	bash scripts/kubevirt-guest.sh
kubevirt-verify:
	bash scripts/kubevirt-verify.sh
verify:
	$(PYTHON) -m compileall -q src tests scripts/meta-agent.py scripts/boot-test-buildroot.py
	bash -n scripts/*.sh os/build-os.sh os/debian-live/build.sh
	$(PYTHON) -m pytest -q
clean:
	rm -rf .pytest_cache build/__pycache__ src/aether/__pycache__ tests/__pycache__

platform-runtime:
	@test -n "$(MODE)" || (echo 'Usage: make platform-runtime MODE=secure-boot-check' >&2; exit 2)
	bash scripts/platform-runtime.sh "$(MODE)" $(ARGS)
cgroup-run:
	@test -n "$(PROFILE)" -a -n "$(COMMAND)" || (echo 'Usage: make cgroup-run PROFILE=balanced COMMAND="command args"' >&2; exit 2)
	python scripts/cgroup_run.py --profile "$(PROFILE)" -- bash -lc "$(COMMAND)"
model-verify:
	python scripts/model_registry.py
