// SPDX-License-Identifier: GPL-2.0
/*
 * rvcictl - exercise /dev/rvci from userspace: the parts a shell cannot reach
 * (ioctl, poll, O_NONBLOCK).
 *
 *   rvcictl stats          print FIFO statistics (RVCI_IOC_GET_STATS)
 *   rvcictl reset          empty the FIFO and zero the statistics (RVCI_IOC_RESET)
 *   rvcictl poll           print which events poll() reports right now
 *   rvcictl nb-read        one non-blocking read: bytes read, or the errno name
 *   rvcictl fill           non-blocking writes until the FIFO is full: bytes written
 *
 * Output is key=value lines so tests can parse it. Exit status 0 on success.
 */
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>

#include "rvci_chardev.h"

#define DEV "/dev/rvci"

static int open_dev(int flags)
{
	int fd = open(DEV, flags);

	if (fd < 0)
		fprintf(stderr, "rvcictl: %s: %s\n", DEV, strerror(errno));
	return fd;
}

static const char *errno_name(int err)
{
	switch (err) {
	case EAGAIN: return "EAGAIN";
	case EINTR:  return "EINTR";
	case EFAULT: return "EFAULT";
	default:     return strerror(err);
	}
}

static int cmd_stats(void)
{
	struct rvci_stats st;
	int fd = open_dev(O_RDONLY);

	if (fd < 0)
		return 1;
	if (ioctl(fd, RVCI_IOC_GET_STATS, &st) < 0) {
		perror("rvcictl: RVCI_IOC_GET_STATS");
		close(fd);
		return 1;
	}
	printf("size=%u\nused=%u\nbytes_written=%llu\nbytes_read=%llu\nwrites=%llu\nreads=%llu\n",
	       st.size, st.used, (unsigned long long)st.bytes_written,
	       (unsigned long long)st.bytes_read, (unsigned long long)st.writes,
	       (unsigned long long)st.reads);
	close(fd);
	return 0;
}

static int cmd_reset(void)
{
	int fd = open_dev(O_RDONLY);
	int ret;

	if (fd < 0)
		return 1;
	ret = ioctl(fd, RVCI_IOC_RESET);
	if (ret < 0)
		perror("rvcictl: RVCI_IOC_RESET");
	close(fd);
	return ret < 0;
}

static int cmd_poll(void)
{
	struct pollfd pfd;
	int fd = open_dev(O_RDWR | O_NONBLOCK);

	if (fd < 0)
		return 1;
	pfd.fd = fd;
	pfd.events = POLLIN | POLLOUT;
	if (poll(&pfd, 1, 0) < 0) {
		perror("rvcictl: poll");
		close(fd);
		return 1;
	}
	printf("readable=%d\nwritable=%d\n", !!(pfd.revents & POLLIN), !!(pfd.revents & POLLOUT));
	close(fd);
	return 0;
}

static int cmd_nb_read(void)
{
	char buf[256];
	int fd = open_dev(O_RDONLY | O_NONBLOCK);
	ssize_t n;

	if (fd < 0)
		return 1;
	n = read(fd, buf, sizeof(buf));
	if (n < 0)
		printf("error=%s\n", errno_name(errno));
	else
		printf("read=%zd\n", n);
	close(fd);
	return 0;
}

static int cmd_fill(void)
{
	char buf[256];
	int fd = open_dev(O_WRONLY | O_NONBLOCK);
	size_t total = 0;
	ssize_t n;

	if (fd < 0)
		return 1;
	memset(buf, 'x', sizeof(buf));
	while ((n = write(fd, buf, sizeof(buf))) > 0)
		total += (size_t)n;
	printf("written=%zu\nstop=%s\n", total, n < 0 ? errno_name(errno) : "EOF");
	close(fd);
	return 0;
}

int main(int argc, char **argv)
{
	static const struct {
		const char *name;
		int (*fn)(void);
	} cmds[] = {
		{ "stats", cmd_stats }, { "reset", cmd_reset }, { "poll", cmd_poll },
		{ "nb-read", cmd_nb_read }, { "fill", cmd_fill },
	};
	size_t i;

	if (argc == 2)
		for (i = 0; i < sizeof(cmds) / sizeof(cmds[0]); i++)
			if (strcmp(argv[1], cmds[i].name) == 0)
				return cmds[i].fn();

	fprintf(stderr, "usage: rvcictl stats|reset|poll|nb-read|fill\n");
	return 2;
}
