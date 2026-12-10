SHELL := /usr/bin/env bash
.DEFAULT_GOAL := help
.PHONY: help verify test api vm-disk vm-run vm-status vm-pause vm-resume vm-shutdown vm-snapshot os dev gaming ai agents workers meta bench security
ACCEL ?= auto
GPU ?= none
AI_BACKEND ?= cpu
help:
	@echo 'AETHER-VM Ω³: verify test api vm-disk vm-run vm-status vm-pause vm-resume vm-shutdown vm-snapshot os dev gaming ai agents workers meta bench security'
verify:
	@bash scripts/verify.sh
test:
	@python3 -m pytest -q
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
	@bash os/build-os.sh
dev:
	@docker compose --profile dev up -d
gaming:
	@GPU=$(GPU) bash scripts/gaming-mode.sh
ai:
	@AI_BACKEND=$(AI_BACKEND) bash scripts/ai-mode.sh
agents:
	@bash scripts/agent-mode.sh
workers:
	@GPU=$(GPU) bash scripts/worker-mode.sh
meta:
	@bash scripts/meta-agent.sh --once
bench:
	@bash scripts/bench.sh
security:
	@bash scripts/security-audit.sh
