#!/bin/sh
# Runs after the target rootfs is populated, before images are created.
# $1 = path to target/ directory.
set -eu
TARGET_DIR="$1"

# Record build metadata inside the image so tests can check it.
{
    echo "BUILD_ID=${GITHUB_RUN_ID:-local}"
    echo "GIT_SHA=$(git -C "${BR2_EXTERNAL_RVCI_PATH}" rev-parse --short HEAD 2>/dev/null || echo unknown)"
} > "${TARGET_DIR}/etc/rvci-release"
