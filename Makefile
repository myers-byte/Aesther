SHELL := /bin/bash
PYTHON ?= python3
.PHONY: api boot-test-buildroot cgroup-run clean cloud-init-seed compose-agents compose-ai compose-config compose-down compose-observability compose-up compose-workers desktop-image gaming gaming-vm help host-check install k3s-bootstrap k8s-deploy kubevirt-guest kubevirt-install kubevirt-verify lint meta meta-once model-verify os os-arm64 ostree-rollback ostree-stage ostree-status platform-runtime rt-bench sbom test timeline-verify verify virtctl-install vm-disk vm-multiarch vm-run vm-snapshot-create vm-snapshot-list vm-snapshot-restore
help:
	@echo "AETHER-VM targets: api boot-test-buildroot cgroup-run clean cloud-init-seed compose-agents compose-ai compose-config compose-down compose-observability compose-up compose-workers desktop-image gaming gaming-vm host-check install k3s-bootstrap k8s-deploy kubevirt-guest kubevirt-install kubevirt-verify lint meta meta-once model-verify os os-arm64 ostree-rollback ostree-stage ostree-status platform-runtime rt-bench sbom test timeline-verify verify virtctl-install vm-disk vm-multiarch vm-run vm-snapshot-create vm-snapshot-list vm-snapshot-restore"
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
cloud-init-seed:
	@test -n "$(DIR)" || (echo 'Usage: make cloud-init-seed DIR=./cloud-init [OUTPUT=build/cloud-init/seed.iso]' >&2; exit 2)
	@if [[ -n "$(OUTPUT)" ]]; then bash scripts/cloud-init-seed.sh "$(DIR)" "$(OUTPUT)"; else bash scripts/cloud-init-seed.sh "$(DIR)"; fi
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
os-arm64:
	./scripts/build-os-arm64.sh
	$(PYTHON) scripts/boot-test-buildroot-arm64.py
timeline-verify:
	$(PYTHON) scripts/timeline-acceptance.py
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
	docker compose -f compose.yaml -f compose.hardening.yaml config --quiet
compose-up:
	docker compose up -d --build control-center

compose-agents:
	docker compose -f compose.yaml -f compose.hardening.yaml --profile agents up -d --build
compose-ai:
	docker compose -f compose.yaml -f compose.hardening.yaml --profile ai-cpu up -d --build
compose-workers:
	docker compose -f compose.yaml -f compose.hardening.yaml --profile workers up -d --build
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
lint:
	$(PYTHON) -m ruff check src tests scripts workers agents
	$(PYTHON) -m ruff format --check src tests scripts workers agents
verify: lint
	$(PYTHON) -m compileall -q src tests scripts workers agents
	bash -n scripts/*.sh os/build-os.sh os/debian-live/build.sh
	$(PYTHON) -m pytest -q
clean:
	rm -rf .pytest_cache build/__pycache__ src/aether/__pycache__ tests/__pycache__

platform-runtime:
	@test -n "$(MODE)" || (echo 'Usage: make platform-runtime MODE=secure-boot-check' >&2; exit 2)
	bash scripts/platform-runtime.sh "$(MODE)" $(ARGS)
cgroup-run:
	@test -n "$(PROFILE)" -a -n "$(COMMAND)" || (echo 'Usage: make cgroup-run PROFILE=balanced COMMAND="command args"' >&2; exit 2)
	$(PYTHON) scripts/cgroup_run.py --profile "$(PROFILE)" -- bash -lc "$(COMMAND)"
model-verify:
	$(PYTHON) scripts/model_registry.py

ostree-stage:
	@test -n "$(REMOTE)" -a -n "$(REF)" || (echo 'Usage: make ostree-stage REMOTE=stable REF=aetheros/x86_64/stable' >&2; exit 2)
	sudo $(PYTHON) scripts/ostree-transaction.py stage "$(REMOTE)" "$(REF)"
ostree-rollback:
	sudo $(PYTHON) scripts/ostree-transaction.py rollback
ostree-status:
	$(PYTHON) scripts/ostree-transaction.py status
