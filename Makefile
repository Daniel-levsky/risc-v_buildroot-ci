# Single entry point for local builds, Docker and CI.
# CI only calls `make build` and `make test`; all logic lives here.

# Target architecture. Deliberately not called ARCH: a command-line ARCH= would
# be passed down to Buildroot and the kernel build and override their own.
RVCI_ARCH   ?= riscv64
DEFCONFIG   ?= rvci_$(RVCI_ARCH)_virt_defconfig
BR_DIR      := $(CURDIR)/buildroot
EXTERNAL    := $(CURDIR)/external
O           ?= $(CURDIR)/output/$(RVCI_ARCH)
IMAGES      := $(O)/images

# Caches shared between builds (mounted/cached in CI).
export BR2_DL_DIR     ?= $(CURDIR)/.cache/dl
export BR2_CCACHE_DIR ?= $(CURDIR)/.cache/ccache

JOBS        ?= $(shell nproc)
DOCKER_IMG  ?= rvci-builder:local
REPORTS     := $(CURDIR)/reports

BR_MAKE = $(MAKE) -C $(BR_DIR) O=$(O) BR2_EXTERNAL=$(EXTERNAL)

.PHONY: help config build menuconfig savedefconfig test unit run metrics \
        docker-image docker-build docker-test docker-unit docker-shell docker-metrics ci clean distclean \
        jenkins-up jenkins-down jenkins-logs

help:
	@echo "Architecture: RVCI_ARCH=$(RVCI_ARCH) (riscv64 | aarch64), e.g. make build RVCI_ARCH=aarch64"
	@echo "make build          - configure ($(DEFCONFIG)) and build images into $(IMAGES)"
	@echo "make test           - boot images in QEMU and run pytest (JUnit -> reports/)"
	@echo "make unit           - host unit tests of apps/pcap-analyzer (ASan/UBSan)"
	@echo "make metrics        - build time and size per package -> reports/<arch>/build-metrics.json"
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
	@mkdir -p $(REPORTS)/$(RVCI_ARCH)
	python3 -m pytest tests --arch=$(RVCI_ARCH) --images-dir=$(IMAGES) \
		--log-dir=$(REPORTS)/$(RVCI_ARCH) --junitxml=$(REPORTS)/$(RVCI_ARCH)/junit.xml \
		-o junit_suite_name=boot-$(RVCI_ARCH)

# Host build of our own C++ code with sanitizers: catches out-of-bounds reads
# in the packet decoder long before the code runs on the target.
UNIT_BUILD := $(CURDIR)/build/pcap-analyzer
unit:
	@mkdir -p $(REPORTS)
	cmake -S apps/pcap-analyzer -B $(UNIT_BUILD) -DCMAKE_BUILD_TYPE=Debug \
		-DCMAKE_CXX_FLAGS="-fsanitize=address,undefined -fno-sanitize-recover=all -fno-omit-frame-pointer"
	cmake --build $(UNIT_BUILD) -j$(JOBS)
	ctest --test-dir $(UNIT_BUILD) --output-on-failure --output-junit $(REPORTS)/unit-junit.xml

run:
	scripts/run-qemu.sh $(RVCI_ARCH) $(IMAGES)

# Buildroot's own instrumentation: graph-build reads build/build-time.log,
# graph-size writes per-package installed sizes. PNG charts land in $(O)/graphs.
metrics:
	$(BR_MAKE) graph-build graph-size BR2_GRAPH_OUT=png
	python3 scripts/build-metrics.py $(O) $(RVCI_ARCH) $(REPORTS)/$(RVCI_ARCH)/build-metrics.json

# ---- Docker wrappers: same targets, reproducible environment ----
# The container runs as the calling user (files in the checkout stay theirs).
# Host passwd/group give that uid a name and home: ssh and ssh-keygen in the
# SSH tests refuse to run for a uid that has no passwd entry.
DOCKER_RUN = docker run --rm $(DOCKER_TTY) \
	-u $(shell id -u):$(shell id -g) \
	-v /etc/passwd:/etc/passwd:ro -v /etc/group:/etc/group:ro \
	-v $(CURDIR):$(CURDIR) -w $(CURDIR) \
	-e GITHUB_RUN_ID $(DOCKER_IMG)
DOCKER_TTY ?= -it

docker-image:
	docker build -t $(DOCKER_IMG) docker

docker-build:
	$(DOCKER_RUN) make build RVCI_ARCH=$(RVCI_ARCH)

docker-test:
	$(DOCKER_RUN) make test RVCI_ARCH=$(RVCI_ARCH)

docker-unit:
	$(DOCKER_RUN) make unit

docker-metrics:
	$(DOCKER_RUN) make metrics RVCI_ARCH=$(RVCI_ARCH)

docker-shell:
	$(DOCKER_RUN) bash

ci: unit build test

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
	rm -rf $(O) $(REPORTS)/$(RVCI_ARCH) $(UNIT_BUILD)

distclean: clean
	rm -rf $(CURDIR)/output $(REPORTS) $(CURDIR)/.cache
