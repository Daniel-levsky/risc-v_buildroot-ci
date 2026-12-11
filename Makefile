# Single entry point for local builds, Docker and CI.
# CI only calls `make build` and `make test`; all logic lives here.

DEFCONFIG   ?= rvci_riscv64_virt_defconfig
BR_DIR      := $(CURDIR)/buildroot
EXTERNAL    := $(CURDIR)/external
O           ?= $(CURDIR)/output
IMAGES      := $(O)/images

# Caches shared between builds (mounted/cached in CI).
export BR2_DL_DIR     ?= $(CURDIR)/.cache/dl
export BR2_CCACHE_DIR ?= $(CURDIR)/.cache/ccache

JOBS        ?= $(shell nproc)
DOCKER_IMG  ?= rvci-builder:local
REPORTS     := $(CURDIR)/reports

BR_MAKE = $(MAKE) -C $(BR_DIR) O=$(O) BR2_EXTERNAL=$(EXTERNAL)

.PHONY: help config build menuconfig savedefconfig test run \
        docker-image docker-build docker-test docker-shell ci clean distclean \
        jenkins-up jenkins-down jenkins-logs

help:
	@echo "make build          - configure ($(DEFCONFIG)) and build images into $(IMAGES)"
	@echo "make test           - boot images in QEMU and run pytest (JUnit -> reports/)"
	@echo "make run            - boot images interactively (exit: Ctrl-A X)"
	@echo "make menuconfig     - Buildroot menuconfig; then 'make savedefconfig'"
	@echo "make docker-image   - build the builder Docker image"
	@echo "make docker-build   - make build inside Docker"
	@echo "make docker-test    - make test inside Docker"
	@echo "make docker-shell   - interactive shell in the builder image"
	@echo "make jenkins-up     - local Jenkins in Docker on http://localhost:8080 (admin/admin)"
	@echo "make jenkins-down   - stop local Jenkins (data stays in $(JENKINS_HOME_DIR))"

$(O)/.config: $(EXTERNAL)/configs/$(DEFCONFIG)
	@test -f $(BR_DIR)/Makefile || { echo "buildroot/ is empty: run 'git submodule update --init'"; exit 1; }
	$(BR_MAKE) $(DEFCONFIG)

config: $(O)/.config

build: $(O)/.config
	$(BR_MAKE) -j$(JOBS)
	@ls -lh $(IMAGES)

menuconfig: $(O)/.config
	$(BR_MAKE) menuconfig

savedefconfig: $(O)/.config
	$(BR_MAKE) savedefconfig BR2_DEFCONFIG=$(EXTERNAL)/configs/$(DEFCONFIG)

test:
	@mkdir -p $(REPORTS)
	python3 -m pytest tests --images-dir=$(IMAGES) --log-dir=$(REPORTS) \
		--junitxml=$(REPORTS)/junit.xml

run:
	scripts/run-qemu.sh $(IMAGES)

# ---- Docker wrappers: same targets, reproducible environment ----
DOCKER_RUN = docker run --rm $(DOCKER_TTY) \
	-u $(shell id -u):$(shell id -g) \
	-v $(CURDIR):$(CURDIR) -w $(CURDIR) \
	-e GITHUB_RUN_ID $(DOCKER_IMG)
DOCKER_TTY ?= -it

docker-image:
	docker build -t $(DOCKER_IMG) docker

docker-build:
	$(DOCKER_RUN) make build

docker-test:
	$(DOCKER_RUN) make test

docker-shell:
	$(DOCKER_RUN) bash

ci: build test

# ---- Local Jenkins (stage 5) ----
JENKINS_HOME_DIR ?= $(HOME)/.rvci-jenkins
JENKINS_ENV = JENKINS_HOME_DIR=$(JENKINS_HOME_DIR) RVCI_UID=$(shell id -u) RVCI_GID=$(shell id -g) \
	DOCKER_GID=$(shell stat -c %g /var/run/docker.sock 2>/dev/null || echo 999)
COMPOSE = $(JENKINS_ENV) docker compose -f jenkins/docker-compose.yml

jenkins-up:
	mkdir -p $(JENKINS_HOME_DIR)
	$(COMPOSE) up -d --build
	@echo "Jenkins: http://localhost:8080  (admin / $${JENKINS_ADMIN_PASSWORD:-admin})"

jenkins-down:
	$(COMPOSE) down

jenkins-logs:
	$(COMPOSE) logs -f

clean:
	rm -rf $(O) $(REPORTS)

distclean: clean
	rm -rf $(CURDIR)/.cache
