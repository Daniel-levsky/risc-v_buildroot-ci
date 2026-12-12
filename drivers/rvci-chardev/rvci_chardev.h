/* SPDX-License-Identifier: GPL-2.0 WITH Linux-syscall-note */
/*
 * Userspace interface of rvci_chardev (/dev/rvci). Shared by the module and
 * by rvcictl, so both always agree on the ioctl numbers and the struct layout.
 */
#ifndef RVCI_CHARDEV_H
#define RVCI_CHARDEV_H

#include <linux/ioctl.h>
#include <linux/types.h>

/* Fixed-size fields only: the layout is the same for 32- and 64-bit callers. */
struct rvci_stats {
	__u64 bytes_written;
	__u64 bytes_read;
	__u64 writes;
	__u64 reads;
	__u32 size;	/* FIFO capacity, bytes */
	__u32 used;	/* bytes waiting to be read */
};

#define RVCI_IOC_MAGIC		0xC7
#define RVCI_IOC_GET_STATS	_IOR(RVCI_IOC_MAGIC, 1, struct rvci_stats)
#define RVCI_IOC_RESET		_IO(RVCI_IOC_MAGIC, 2)

#endif /* RVCI_CHARDEV_H */
