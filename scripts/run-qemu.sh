#!/bin/sh
# Boot the Buildroot images in QEMU's "virt" machine.
#   scripts/run-qemu.sh ARCH IMAGES_DIR [extra QEMU args]     ARCH: riscv64 | aarch64
# Command lines follow buildroot/board/qemu/<arch>-virt/readme.txt.
#
# riscv64: QEMU loads OpenSBI (fw_jump.bin, M-mode firmware) as -bios and
#          U-Boot (u-boot.bin) where fw_jump jumps to. OpenSBI switches to S-mode
#          and starts U-Boot, which loads /boot/Image from the root filesystem
#          and boots it with the device tree QEMU generated.
# aarch64: QEMU boots the kernel Image directly (EL1), no firmware stage.
# Both: Linux mounts /dev/vda (rootfs.ext2) and starts init.
#
# The disk is attached explicitly as virtio-blk: older QEMU (8.2 in Ubuntu 24.04)
# does not map a bare -drive to virtio on riscv virt, and the kernel would wait
# for /dev/vda forever. snapshot=on keeps rootfs.ext2 unchanged between runs.
#
# RVCI_SSH_PORT=<port>: forward 127.0.0.1:<port> on the host to the guest's sshd.
# RVCI_GDB_PORT=<port>: QEMU's gdbstub on 127.0.0.1:<port> (gdb: target remote :<port>).
#                       The guest keeps running; gdb stops it when it attaches.
set -eu
ARCH="${1:?usage: run-qemu.sh ARCH IMAGES_DIR [qemu args]}"
IMAGES="${2:?usage: run-qemu.sh ARCH IMAGES_DIR [qemu args]}"
shift 2

HOSTFWD=""
if [ -n "${RVCI_SSH_PORT:-}" ]; then
    HOSTFWD=",hostfwd=tcp:127.0.0.1:${RVCI_SSH_PORT}-:22"
fi

GDB=""
if [ -n "${RVCI_GDB_PORT:-}" ]; then
    GDB="-gdb tcp:127.0.0.1:${RVCI_GDB_PORT}"
fi

COMMON="-smp 2 -m 1G -nographic \
    -drive file=${IMAGES}/rootfs.ext2,format=raw,if=none,id=hd0,snapshot=on \
    -device virtio-blk-device,drive=hd0 \
    -netdev user,id=net0${HOSTFWD} -device virtio-net-device,netdev=net0 ${GDB}"

case "${ARCH}" in
riscv64)
    # shellcheck disable=SC2086
    # Kernel command line comes from U-Boot (CONFIG_BOOTARGS in uboot.fragment).
    exec qemu-system-riscv64 -M virt -bios "${IMAGES}/fw_jump.bin" \
        -kernel "${IMAGES}/u-boot.bin" ${COMMON} "$@"
    ;;
aarch64)
    # shellcheck disable=SC2086
    exec qemu-system-aarch64 -M virt -cpu cortex-a53 -kernel "${IMAGES}/Image" ${COMMON} \
        -append "rootwait root=/dev/vda ro console=ttyAMA0" "$@"
    ;;
*)
    echo "run-qemu.sh: unknown ARCH '${ARCH}' (riscv64 | aarch64)" >&2
    exit 1
    ;;
esac
