# Build + test environment: Buildroot host dependencies, QEMU, Python test deps.
# Same image is used locally and in CI, so "works on my machine" == "works in CI".
FROM ubuntu:24.04

ARG DEBIAN_FRONTEND=noninteractive

# Buildroot mandatory packages (see buildroot/docs/manual "System requirements")
# plus ccache, QEMU for riscv64 (qemu-system-misc) and aarch64 (qemu-system-arm),
# Python test deps (distro packages: pinned by the base image, no PyPI needed),
# gdb-multiarch for debugging the guest kernel through QEMU's gdbstub.
RUN apt-get update && apt-get install -y --no-install-recommends \
        bash bc binutils build-essential bzip2 ca-certificates ccache cpio \
        cmake diffutils file findutils git gzip libncurses-dev make patch perl \
        python3 rsync sed tar unzip wget xz-utils \
        qemu-system-misc qemu-system-arm python3-pytest python3-pexpect python3-matplotlib openssh-client gdb-multiarch \
        locales \
    && sed -i 's/# en_US.UTF-8/en_US.UTF-8/' /etc/locale.gen && locale-gen \
    && rm -rf /var/lib/apt/lists/*

ENV LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8

# Buildroot refuses to run as root by default; containers run as the caller's uid.
# git needs to trust the bind-mounted checkout owned by another uid.
RUN git config --system --add safe.directory '*'

# Shared cache mount point for CI (Jenkins mounts a named volume here).
# World-writable so the volume is writable for any build uid.
RUN mkdir -p /cache && chmod 1777 /cache
