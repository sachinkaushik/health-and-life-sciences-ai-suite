# SPDX-FileCopyrightText: (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0
#
# Data Digitization: `make up` builds the app images and starts every service. See README.md.

SHELL := /bin/bash
COMPOSE := docker compose

# false: build the app images from source; true: run published images (none are published yet).
REGISTRY ?= false
REGISTRY_URL ?= intel/
TAG ?= latest
BIND_ADDRESS ?= 127.0.0.1
UI_PORT ?= 8090
# Device access: host render/video groups and the NPU, when present.
RENDER_GID ?= $(shell getent group render | cut -d: -f3)
VIDEO_GID ?= $(shell getent group video | cut -d: -f3)
NPU_DEVICE ?= $(if $(wildcard /dev/accel/accel0),/dev/accel/accel0,/dev/null)
# The TPM that signs approved observations, and the host group that may use it, when present.
TPM_DEVICE ?= $(if $(wildcard /dev/tpmrm0),/dev/tpmrm0,/dev/null)
TSS_GID ?= $(or $(shell getent group tss | cut -d: -f3),65534)
export REGISTRY_URL TAG BIND_ADDRESS UI_PORT RENDER_GID VIDEO_GID NPU_DEVICE TPM_DEVICE TSS_GID

.DEFAULT_GOAL := help
.PHONY: help setup build pull download-models up down restart logs status test

help: ## List the targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  make %-16s %s\n", $$1, $$2}'

setup: ## Create the host folders
	@mkdir -p models/speech-to-text models/vision-language models/ocr \
		data/evidence-store data/speech-to-text logs metrics

build: setup ## Build the app images from source
	$(COMPOSE) build

pull: setup ## Pull the published images (speech to text, OVMS, metrics)
	$(COMPOSE) pull --ignore-pull-failures audio-analyzer ovms metrics-collector

download-models: setup ## Download the models in configs/model-config.yaml (skips those present)
	$(COMPOSE) run --rm --no-deps audio-analyzer download
	$(COMPOSE) run --rm --no-deps ovms download
	$(COMPOSE) run --rm --no-deps --build digitization-service python -m app.ocr

up: setup ## Start every service and wait until healthy (REGISTRY=true|false)
	@if [ "$(REGISTRY)" = "true" ]; then \
		echo "Using registry images ($(REGISTRY_URL)hl-ai-data-digitization-*:$(TAG))..."; \
		$(COMPOSE) up -d --wait --pull missing --no-build --remove-orphans; \
	else \
		echo "Building local images from source..."; \
		$(COMPOSE) up -d --wait --build --remove-orphans; \
	fi
	@echo "Data Digitization: http://$(BIND_ADDRESS):$(UI_PORT)"

down: ## Stop and remove the containers (models and data stay)
	$(COMPOSE) down

restart: ## Restart every service
	$(COMPOSE) restart

logs: ## Follow the logs (make logs SERVICE=digitization-service for one)
	$(COMPOSE) logs -f --tail=100 $(SERVICE)

status: ## Container state and health
	$(COMPOSE) ps --format 'table {{.Service}}\t{{.State}}\t{{.Status}}'

test: ## Run the digitization-service unit tests in a throwaway container
	docker run --rm -e http_proxy -e https_proxy -e no_proxy \
		-v "$(CURDIR)/services/digitization-service:/src:ro" -v "$(CURDIR)/configs:/configs:ro" \
		-w /src python:3.12-slim sh -c \
		"pip install -q --root-user-action=ignore --disable-pip-version-check -r requirements.txt -r requirements-dev.txt \
		&& python -m pytest -p no:cacheprovider"
