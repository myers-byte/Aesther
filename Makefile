SHELL := /usr/bin/env bash
.DEFAULT_GOAL := help
.PHONY: help verify test audit api vm-disk vm-run vm-status vm-pause vm-resume vm-shutdown vm-snapshot os dev gaming ai agents workers meta bench rt-bench security backup restore desktop engineering devsdk browser microsoft-webapps digital-twin supply-chain
ACCEL ?= auto
GPU ?= none
AI_BACKEND ?= cpu
ACTION ?= status
AETHER_ARCH ?= x86_64
help:
	@echo 'AETHER-VM Ω³ targets: verify test audit api vm-disk vm-run vm-status vm-pause vm-resume vm-shutdown vm-snapshot os dev gaming ai agents workers meta bench rt-bench security backup restore desktop engineering devsdk browser microsoft-webapps digital-twin supply-chain'
verify:
	@bash scripts/verify.sh
test:
	@python3 -m pytest -q
audit:
	@python3 scripts/requirements-audit.py
api:
	@PYTHONPATH=src python3 -m aether.api
vm-disk:
	@mkdir -p build && qemu-img create -f qcow2 -o preallocation=metadata build/aether-guest.qcow2 16G
vm-run:
	@AETHER_ACCEL=$(ACCEL) bash scripts/run-vm.sh
vm-status:
	@bash scripts/vm-control.sh status
vm-pause:
	@bash scripts/vm-control.sh pause
vm-resume:
	@bash scripts/vm-control.sh resume
vm-shutdown:
	@bash scripts/vm-control.sh shutdown
vm-snapshot:
	@bash scripts/vm-control.sh $(ACTION)
os:
	@AETHER_ARCH=$(AETHER_ARCH) bash os/build-os.sh
dev:
	@docker compose --profile dev up -d
gaming:
	@GPU=$(GPU) bash scripts/gaming-mode.sh
ai:
	@AI_BACKEND=$(AI_BACKEND) bash scripts/ai-mode.sh
agents:
	@bash scripts/agent-mode.sh
workers:
	@bash scripts/worker-mode.sh
meta:
	@bash scripts/meta-agent.sh --once
bench:
	@bash scripts/bench.sh
rt-bench:
	@bash scripts/rt-bench.sh
security:
	@bash scripts/security-audit.sh
backup:
	@bash scripts/backup-vm.sh
restore:
	@bash scripts/restore-vm.sh $(BACKUP) $(DEST)
desktop:
	@bash scripts/install-desktop-profile.sh
engineering:
	@bash scripts/install-engineering-profile.sh
devsdk:
	@bash scripts/install-dev-profile.sh
browser:
	@bash scripts/browser-profile.sh
microsoft-webapps:
	@bash scripts/microsoft-webapps.sh
digital-twin:
	@bash scripts/digital-twin.sh $(ACTION) $(NAME)
supply-chain:
	@bash scripts/supply-chain-audit.sh
