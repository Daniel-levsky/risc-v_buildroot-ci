#!/bin/sh
# Boot the Buildroot images in QEMU (riscv64 virt machine).
# Command line follows buildroot/board/qemu/riscv64-virt/readme.txt.
#
# Boot chain: QEMU loads OpenSBI (fw_jump.bin, M-mode firmware) as -bios
# and the kernel Image at the address fw_jump jumps to; OpenSBI switches to
# S-mode and jumps to Linux, which mounts /dev/vda (rootfs.ext2) and starts init.
# The disk is attached explicitly as virtio-blk: older QEMU (8.2 in Ubuntu 24.04)
# does not map a bare -drive to virtio on riscv virt, and the kernel would wait
# for /dev/vda forever. snapshot=on keeps rootfs.ext2 unchanged between runs.
set -eu
IMAGES="${1:-output/images}"
shift || true

exec qemu-system-riscv64 \
    -M virt -smp 2 -m 512M \
    -bios "${IMAGES}/fw_jump.bin" \
    -kernel "${IMAGES}/Image" \
    -append "rootwait root=/dev/vda ro console=ttyS0" \
    -drive file="${IMAGES}/rootfs.ext2",format=raw,if=none,id=hd0,snapshot=on \
    -device virtio-blk-device,drive=hd0 \
    -netdev user,id=net0 -device virtio-net-device,netdev=net0 \
    -nographic "$@"
