#!/bin/sh
# Runs after the target rootfs is populated, before images are created.
# Shared by all boards. $1 = path to target/ directory; Buildroot exports
# BR2_CONFIG (path to .config) to post-build scripts.
set -eu
TARGET_DIR="$1"
BR_ARCH="$(sed -n 's/^BR2_ARCH="\(.*\)"$/\1/p' "${BR2_CONFIG}")"

# Record build metadata inside the image so tests can check it.
{
    echo "BUILD_ID=${GITHUB_RUN_ID:-local}"
    echo "ARCH=${BR_ARCH}"
    echo "GIT_SHA=$(git -C "${BR2_EXTERNAL_RVCI_PATH}" rev-parse --short HEAD 2>/dev/null || echo unknown)"
} > "${TARGET_DIR}/etc/rvci-release"
