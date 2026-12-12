// SPDX-License-Identifier: GPL-2.0
/*
 * rvci_chardev - a FIFO character device, /dev/rvci.
 *
 * write() appends to a FIFO in the kernel, read() takes bytes out of it, in
 * order. All openers share the one FIFO, like a named pipe:
 *   - read() on an empty FIFO sleeps until data arrives (-EAGAIN with O_NONBLOCK);
 *   - write() on a full FIFO sleeps until there is room (-EAGAIN with O_NONBLOCK);
 *   - poll() reports readable / writable;
 *   - ioctl() returns statistics (RVCI_IOC_GET_STATS) or empties the FIFO
 *     (RVCI_IOC_RESET).
 * The FIFO size is the module parameter bufsize.
 */
#include <linux/fs.h>
#include <linux/kfifo.h>
#include <linux/miscdevice.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/poll.h>
#include <linux/sizes.h>
#include <linux/string.h>
#include <linux/uaccess.h>
#include <linux/wait.h>

#include "rvci_chardev.h"

static unsigned int bufsize = 4096;
module_param(bufsize, uint, 0444);
MODULE_PARM_DESC(bufsize, "FIFO size in bytes, 2..1M, rounded up to a power of two (default 4096)");

static struct rvci_dev {
	struct kfifo fifo;
	struct mutex lock;		/* protects fifo and stats */
	wait_queue_head_t readq;	/* readers waiting for data */
	wait_queue_head_t writeq;	/* writers waiting for room */
	struct rvci_stats stats;
} rvci;

static ssize_t rvci_read(struct file *file, char __user *buf, size_t len, loff_t *ppos)
{
	unsigned int copied;
	int ret;

	if (mutex_lock_interruptible(&rvci.lock))
		return -ERESTARTSYS;

	/*
	 * Never sleep holding the lock: a writer needs it to add data. The
	 * condition is checked again under the lock after every wake-up.
	 */
	while (kfifo_is_empty(&rvci.fifo)) {
		mutex_unlock(&rvci.lock);
		if (file->f_flags & O_NONBLOCK)
			return -EAGAIN;
		if (wait_event_interruptible(rvci.readq, !kfifo_is_empty(&rvci.fifo)))
			return -ERESTARTSYS;
		if (mutex_lock_interruptible(&rvci.lock))
			return -ERESTARTSYS;
	}

	ret = kfifo_to_user(&rvci.fifo, buf, len, &copied);
	if (!ret) {
		rvci.stats.bytes_read += copied;
		rvci.stats.reads++;
	}
	mutex_unlock(&rvci.lock);

	if (ret)
		return ret;
	wake_up_interruptible(&rvci.writeq);
	return copied;
}

static ssize_t rvci_write(struct file *file, const char __user *buf, size_t len, loff_t *ppos)
{
	unsigned int copied;
	int ret;

	if (mutex_lock_interruptible(&rvci.lock))
		return -ERESTARTSYS;

	while (kfifo_is_full(&rvci.fifo)) {
		mutex_unlock(&rvci.lock);
		if (file->f_flags & O_NONBLOCK)
			return -EAGAIN;
		if (wait_event_interruptible(rvci.writeq, !kfifo_is_full(&rvci.fifo)))
			return -ERESTARTSYS;
		if (mutex_lock_interruptible(&rvci.lock))
			return -ERESTARTSYS;
	}

	/* A short write when the FIFO has less room than len, like a pipe. */
	ret = kfifo_from_user(&rvci.fifo, buf, len, &copied);
	if (!ret) {
		rvci.stats.bytes_written += copied;
		rvci.stats.writes++;
	}
	mutex_unlock(&rvci.lock);

	if (ret)
		return ret;
	wake_up_interruptible(&rvci.readq);
	return copied;
}

static __poll_t rvci_poll(struct file *file, poll_table *wait)
{
	__poll_t mask = 0;

	poll_wait(file, &rvci.readq, wait);
	poll_wait(file, &rvci.writeq, wait);

	mutex_lock(&rvci.lock);
	if (!kfifo_is_empty(&rvci.fifo))
		mask |= EPOLLIN | EPOLLRDNORM;
	if (!kfifo_is_full(&rvci.fifo))
		mask |= EPOLLOUT | EPOLLWRNORM;
	mutex_unlock(&rvci.lock);

	return mask;
}

static long rvci_ioctl(struct file *file, unsigned int cmd, unsigned long arg)
{
	struct rvci_stats st;

	switch (cmd) {
	case RVCI_IOC_GET_STATS:
		mutex_lock(&rvci.lock);
		st = rvci.stats;
		st.size = kfifo_size(&rvci.fifo);
		st.used = kfifo_len(&rvci.fifo);
		mutex_unlock(&rvci.lock);
		return copy_to_user((void __user *)arg, &st, sizeof(st)) ? -EFAULT : 0;

	case RVCI_IOC_RESET:
		mutex_lock(&rvci.lock);
		kfifo_reset(&rvci.fifo);
		memset(&rvci.stats, 0, sizeof(rvci.stats));
		mutex_unlock(&rvci.lock);
		wake_up_interruptible(&rvci.writeq);
		return 0;

	default:
		return -ENOTTY;
	}
}

static const struct file_operations rvci_fops = {
	.owner		= THIS_MODULE,
	.read		= rvci_read,
	.write		= rvci_write,
	.poll		= rvci_poll,
	.unlocked_ioctl	= rvci_ioctl,
	.compat_ioctl	= compat_ptr_ioctl,
	.llseek		= noop_llseek,
};

/* A misc device gets a dynamic minor and its /dev node from devtmpfs. */
static struct miscdevice rvci_misc = {
	.minor	= MISC_DYNAMIC_MINOR,
	.name	= "rvci",
	.fops	= &rvci_fops,
	.mode	= 0666,
};

static int __init rvci_init(void)
{
	int ret;

	if (bufsize < 2 || bufsize > SZ_1M) {
		pr_err("rvci_chardev: bufsize=%u out of range 2..%u\n", bufsize, SZ_1M);
		return -EINVAL;
	}

	ret = kfifo_alloc(&rvci.fifo, bufsize, GFP_KERNEL);
	if (ret)
		return ret;
	mutex_init(&rvci.lock);
	init_waitqueue_head(&rvci.readq);
	init_waitqueue_head(&rvci.writeq);

	ret = misc_register(&rvci_misc);
	if (ret) {
		kfifo_free(&rvci.fifo);
		return ret;
	}
	pr_info("rvci_chardev: /dev/%s ready, FIFO %u bytes\n",
		rvci_misc.name, kfifo_size(&rvci.fifo));
	return 0;
}

static void __exit rvci_exit(void)
{
	misc_deregister(&rvci_misc);
	kfifo_free(&rvci.fifo);
	pr_info("rvci_chardev: unloaded\n");
}

module_init(rvci_init);
module_exit(rvci_exit);

MODULE_AUTHOR("Daniel-levsky");
MODULE_DESCRIPTION("FIFO character device /dev/rvci for the RVCI test image");
MODULE_LICENSE("GPL");
