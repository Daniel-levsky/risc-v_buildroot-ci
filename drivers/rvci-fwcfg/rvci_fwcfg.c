// SPDX-License-Identifier: GPL-2.0
/*
 * rvci_fwcfg - platform driver for QEMU's fw_cfg device, found via Device Tree.
 *
 * fw_cfg is how QEMU hands data to the guest: the host adds items with
 * "-fw_cfg name=opt/...,string=..." or ",file=...", the guest reads them over
 * MMIO. On the "virt" machine of both riscv64 and aarch64 QEMU describes the
 * device in the Device Tree it generates:
 *
 *	fw-cfg@10100000 {			(9020000 on aarch64)
 *		compatible = "qemu,fw-cfg-mmio";
 *		reg = <0x0 0x10100000 0x0 0x18>;
 *		dma-coherent;
 *	};
 *
 * The kernel turns that node into a platform device; this driver matches it by
 * "compatible" and gets probe() called with its registers.
 *
 * Registers (all big-endian, docs/specs/fw_cfg.rst in QEMU):
 *	+0x00 data	reads return the selected item byte by byte
 *	+0x08 selector	16-bit key of the item to read; resets the offset to 0
 *	+0x10 DMA	64-bit address of a struct fw_cfg_dma; writing the low
 *			half starts the transfer
 *
 * Two ways to read an item, chosen with the use_dma attribute:
 *	PIO: one MMIO read per byte - simple, slow (a trap into QEMU each time);
 *	DMA: QEMU copies the item straight into a buffer from dma_alloc_coherent().
 *
 * Userspace interface:
 *	/sys/bus/platform/devices/<dev>/	signature, features, files, select,
 *						use_dma, stats
 *	/dev/rvci-fwcfg				read() returns the selected item
 *
 * Unbinding while /dev/rvci-fwcfg is open is safe: the state lives in a
 * refcounted object, remove() marks it gone and later reads fail with -ENODEV
 * instead of touching unmapped registers.
 */
#include <linux/dma-mapping.h>
#include <linux/fs.h>
#include <linux/io.h>
#include <linux/jiffies.h>
#include <linux/kref.h>
#include <linux/miscdevice.h>
#include <linux/mod_devicetable.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/platform_device.h>
#include <linux/slab.h>
#include <linux/string.h>
#include <linux/sysfs.h>
#include <linux/uaccess.h>

#define DRV_NAME		"rvci_fwcfg"

/* Register offsets on MMIO platforms (ARM, RISC-V). */
#define FW_CFG_REG_DATA		0x00
#define FW_CFG_REG_SEL		0x08
#define FW_CFG_REG_DMA		0x10

/* Well-known keys. */
#define FW_CFG_SIGNATURE	0x00
#define FW_CFG_ID		0x01
#define FW_CFG_FILE_DIR		0x19

#define FW_CFG_ID_TRADITIONAL	BIT(0)
#define FW_CFG_ID_DMA		BIT(1)

/* struct fw_cfg_dma control bits. */
#define FW_CFG_DMA_CTL_ERROR	BIT(0)
#define FW_CFG_DMA_CTL_READ	BIT(1)
#define FW_CFG_DMA_CTL_SKIP	BIT(2)
#define FW_CFG_DMA_CTL_SELECT	BIT(3)

#define FW_CFG_MAX_FILE_PATH	56
#define FW_CFG_DMA_TIMEOUT	(HZ)	/* QEMU completes synchronously */
#define XFER_CHUNK		PAGE_SIZE

/* DMA descriptor, read by the device from guest memory. */
struct fw_cfg_dma {
	__be32 control;
	__be32 length;
	__be64 address;
} __packed;

/* One entry of the file directory (key FW_CFG_FILE_DIR), as on the wire. */
struct fw_cfg_file {
	__be32 size;
	__be16 select;
	__be16 reserved;
	char name[FW_CFG_MAX_FILE_PATH];
} __packed;

struct rvci_fwcfg_file {
	u32 size;
	u16 key;
	char name[FW_CFG_MAX_FILE_PATH];
};

struct rvci_fwcfg {
	struct kref ref;		/* the device + every open file */
	struct mutex lock;		/* the device has one selector: one user at a time */
	bool gone;			/* set by remove(); nothing below is valid then */

	struct device *dev;
	void __iomem *base;
	struct miscdevice misc;
	u32 features;			/* FW_CFG_ID bitmap */

	struct rvci_fwcfg_file *files;
	u32 nfiles;
	const struct rvci_fwcfg_file *sel;	/* item read by /dev/rvci-fwcfg */

	/*
	 * Where the device stands: key and offset after the last access. A read
	 * that continues from there needs no re-select, so cat-ing a file is
	 * O(size), not O(size^2) with PIO.
	 */
	int cur_key;			/* -1: unknown */
	u64 cur_off;

	bool dma_ok;			/* device has DMA and buffers are allocated */
	bool use_dma;
	struct fw_cfg_dma *desc;
	dma_addr_t desc_dma;
	void *dma_buf;
	dma_addr_t dma_buf_dma;
	void *pio_buf;

	u64 pio_bytes, dma_bytes, dma_ops, reselects;
};

static void rvci_fwcfg_release(struct kref *ref)
{
	kfree(container_of(ref, struct rvci_fwcfg, ref));
}

/* ---- PIO ---- */

static void pio_select(struct rvci_fwcfg *fw, u16 key)
{
	iowrite16be(key, fw->base + FW_CFG_REG_SEL);
}

static void pio_read(struct rvci_fwcfg *fw, void *buf, size_t len)
{
	u8 *p = buf;

	while (len--)
		*p++ = ioread8(fw->base + FW_CFG_REG_DATA);
}

/* ---- DMA ---- */

/*
 * Run one DMA operation: control = what to do (+ key << 16 with SELECT),
 * len = bytes to read into dma_buf or to skip.
 */
static int dma_op(struct rvci_fwcfg *fw, u32 control, u32 len)
{
	unsigned long timeout = jiffies + FW_CFG_DMA_TIMEOUT;
	u32 ctrl;

	WRITE_ONCE(fw->desc->control, cpu_to_be32(control));
	WRITE_ONCE(fw->desc->length, cpu_to_be32(len));
	WRITE_ONCE(fw->desc->address, cpu_to_be64(fw->dma_buf_dma));

	/*
	 * iowrite32be() orders the descriptor writes above before the MMIO
	 * write (writel semantics: a write barrier first). High half first:
	 * the write to the low half starts the transfer.
	 */
	iowrite32be(upper_32_bits(fw->desc_dma), fw->base + FW_CFG_REG_DMA);
	iowrite32be(lower_32_bits(fw->desc_dma), fw->base + FW_CFG_REG_DMA + 4);

	/* The device clears control when done, leaving only the error bit. */
	for (;;) {
		ctrl = be32_to_cpu(READ_ONCE(fw->desc->control));
		if (!(ctrl & ~FW_CFG_DMA_CTL_ERROR))
			break;
		if (time_after(jiffies, timeout))
			return -ETIMEDOUT;
		cpu_relax();
	}
	/* Data in dma_buf is complete once control says so. */
	dma_rmb();
	fw->dma_ops++;
	return (ctrl & FW_CFG_DMA_CTL_ERROR) ? -EIO : 0;
}

/* ---- Position the device at (key, off) ---- */

static int seek_item(struct rvci_fwcfg *fw, u16 key, u64 off)
{
	int ret;

	if (fw->cur_key == key && fw->cur_off == off)
		return 0;

	fw->reselects++;
	fw->cur_key = -1;
	if (fw->use_dma) {
		/* SELECT and SKIP in one operation. */
		ret = dma_op(fw, (u32)key << 16 | FW_CFG_DMA_CTL_SELECT | FW_CFG_DMA_CTL_SKIP, off);
		if (ret)
			return ret;
	} else {
		pio_select(fw, key);
		for (u64 i = 0; i < off; i++)
			ioread8(fw->base + FW_CFG_REG_DATA);
	}
	fw->cur_key = key;
	fw->cur_off = off;
	return 0;
}

/* Read len bytes at the current position into a kernel buffer. */
static int read_chunk(struct rvci_fwcfg *fw, void **data, size_t len)
{
	int ret;

	if (fw->use_dma) {
		ret = dma_op(fw, FW_CFG_DMA_CTL_READ, len);
		if (ret) {
			fw->cur_key = -1;
			return ret;
		}
		*data = fw->dma_buf;
		fw->dma_bytes += len;
	} else {
		pio_read(fw, fw->pio_buf, len);
		*data = fw->pio_buf;
		fw->pio_bytes += len;
	}
	fw->cur_off += len;
	return 0;
}

/* ---- /dev/rvci-fwcfg ---- */

static int rvci_fwcfg_open(struct inode *inode, struct file *file)
{
	/*
	 * misc_open() calls this under misc_mtx, which misc_deregister() also
	 * takes, so the object is alive here; hold it for this file.
	 */
	struct rvci_fwcfg *fw = container_of(file->private_data, struct rvci_fwcfg, misc);

	kref_get(&fw->ref);
	return 0;
}

static int rvci_fwcfg_release_file(struct inode *inode, struct file *file)
{
	struct rvci_fwcfg *fw = container_of(file->private_data, struct rvci_fwcfg, misc);

	kref_put(&fw->ref, rvci_fwcfg_release);
	return 0;
}

static ssize_t rvci_fwcfg_read(struct file *file, char __user *ubuf, size_t len, loff_t *ppos)
{
	struct rvci_fwcfg *fw = container_of(file->private_data, struct rvci_fwcfg, misc);
	const struct rvci_fwcfg_file *item;
	ssize_t done = 0;
	int ret;

	if (*ppos < 0)
		return -EINVAL;
	if (mutex_lock_interruptible(&fw->lock))
		return -ERESTARTSYS;

	if (fw->gone) {
		ret = -ENODEV;
		goto out;
	}
	item = fw->sel;
	if (!item) {
		ret = -ENOENT;		/* nothing selected: echo NAME > select */
		goto out;
	}
	if (*ppos >= item->size) {
		ret = 0;
		goto out;
	}
	len = min_t(u64, len, item->size - *ppos);

	ret = seek_item(fw, item->key, *ppos);
	if (ret)
		goto out;

	while (len) {
		size_t n = min_t(size_t, len, XFER_CHUNK);
		void *data;

		ret = read_chunk(fw, &data, n);
		if (ret)
			break;
		if (copy_to_user(ubuf + done, data, n)) {
			fw->cur_key = -1;
			ret = -EFAULT;
			break;
		}
		done += n;
		len -= n;
		*ppos += n;
	}
out:
	mutex_unlock(&fw->lock);
	return done ? done : ret;
}

static const struct file_operations rvci_fwcfg_fops = {
	.owner		= THIS_MODULE,
	.open		= rvci_fwcfg_open,
	.release	= rvci_fwcfg_release_file,
	.read		= rvci_fwcfg_read,
	.llseek		= default_llseek,
};

/* ---- sysfs: /sys/bus/platform/devices/<dev>/ ---- */

static ssize_t signature_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	return sysfs_emit(buf, "QEMU\n");	/* probe() refuses anything else */
}
static DEVICE_ATTR_RO(signature);

static ssize_t features_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	struct rvci_fwcfg *fw = dev_get_drvdata(dev);

	return sysfs_emit(buf, "%s%s\n",
			  fw->features & FW_CFG_ID_TRADITIONAL ? "traditional" : "",
			  fw->features & FW_CFG_ID_DMA ? " dma" : "");
}
static DEVICE_ATTR_RO(features);

/* One line per item: key, size, name. */
static ssize_t files_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	struct rvci_fwcfg *fw = dev_get_drvdata(dev);
	int len = 0;

	for (u32 i = 0; i < fw->nfiles; i++) {
		const struct rvci_fwcfg_file *f = &fw->files[i];
		int n = snprintf(NULL, 0, "0x%04x %u %s\n", f->key, f->size, f->name);

		if (len + n >= PAGE_SIZE)
			break;	/* sysfs gives one page; fine for QEMU's few dozen items */
		len += sysfs_emit_at(buf, len, "0x%04x %u %s\n", f->key, f->size, f->name);
	}
	return len;
}
static DEVICE_ATTR_RO(files);

static ssize_t select_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	struct rvci_fwcfg *fw = dev_get_drvdata(dev);
	ssize_t ret;

	mutex_lock(&fw->lock);
	ret = sysfs_emit(buf, "%s\n", fw->sel ? fw->sel->name : "");
	mutex_unlock(&fw->lock);
	return ret;
}

static ssize_t select_store(struct device *dev, struct device_attribute *attr,
			    const char *buf, size_t count)
{
	struct rvci_fwcfg *fw = dev_get_drvdata(dev);

	for (u32 i = 0; i < fw->nfiles; i++) {
		if (sysfs_streq(buf, fw->files[i].name)) {
			mutex_lock(&fw->lock);
			fw->sel = &fw->files[i];
			mutex_unlock(&fw->lock);
			return count;
		}
	}
	return -ENOENT;
}
static DEVICE_ATTR_RW(select);

static ssize_t use_dma_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	struct rvci_fwcfg *fw = dev_get_drvdata(dev);

	return sysfs_emit(buf, "%d\n", fw->use_dma);
}

static ssize_t use_dma_store(struct device *dev, struct device_attribute *attr,
			     const char *buf, size_t count)
{
	struct rvci_fwcfg *fw = dev_get_drvdata(dev);
	bool on;
	int ret;

	ret = kstrtobool(buf, &on);
	if (ret)
		return ret;
	if (on && !fw->dma_ok)
		return -EOPNOTSUPP;
	mutex_lock(&fw->lock);
	fw->use_dma = on;
	fw->cur_key = -1;	/* the other path does not know the position */
	mutex_unlock(&fw->lock);
	return count;
}
static DEVICE_ATTR_RW(use_dma);

static ssize_t stats_show(struct device *dev, struct device_attribute *attr, char *buf)
{
	struct rvci_fwcfg *fw = dev_get_drvdata(dev);
	ssize_t ret;

	mutex_lock(&fw->lock);
	ret = sysfs_emit(buf, "pio_bytes=%llu\ndma_bytes=%llu\ndma_ops=%llu\nreselects=%llu\n",
			 fw->pio_bytes, fw->dma_bytes, fw->dma_ops, fw->reselects);
	mutex_unlock(&fw->lock);
	return ret;
}
static DEVICE_ATTR_RO(stats);

static struct attribute *rvci_fwcfg_attrs[] = {
	&dev_attr_signature.attr,
	&dev_attr_features.attr,
	&dev_attr_files.attr,
	&dev_attr_select.attr,
	&dev_attr_use_dma.attr,
	&dev_attr_stats.attr,
	NULL,
};
ATTRIBUTE_GROUPS(rvci_fwcfg);

/* ---- probe / remove ---- */

static int read_file_dir(struct rvci_fwcfg *fw)
{
	struct fw_cfg_file entry;
	__be32 count;

	pio_select(fw, FW_CFG_FILE_DIR);
	pio_read(fw, &count, sizeof(count));
	fw->nfiles = be32_to_cpu(count);
	if (fw->nfiles > 4096)	/* QEMU's limit is far lower: garbage */
		return -EIO;

	fw->files = devm_kcalloc(fw->dev, fw->nfiles, sizeof(*fw->files), GFP_KERNEL);
	if (!fw->files && fw->nfiles)
		return -ENOMEM;

	for (u32 i = 0; i < fw->nfiles; i++) {
		pio_read(fw, &entry, sizeof(entry));
		fw->files[i].size = be32_to_cpu(entry.size);
		fw->files[i].key = be16_to_cpu(entry.select);
		strscpy(fw->files[i].name, entry.name, sizeof(fw->files[i].name));
	}
	return 0;
}

static int setup_dma(struct rvci_fwcfg *fw)
{
	int ret;

	/* The descriptor holds a 64-bit address: any DMA address will do. */
	ret = dma_set_mask_and_coherent(fw->dev, DMA_BIT_MASK(64));
	if (ret)
		return ret;
	fw->desc = dmam_alloc_coherent(fw->dev, sizeof(*fw->desc), &fw->desc_dma, GFP_KERNEL);
	fw->dma_buf = dmam_alloc_coherent(fw->dev, XFER_CHUNK, &fw->dma_buf_dma, GFP_KERNEL);
	if (!fw->desc || !fw->dma_buf)
		return -ENOMEM;
	return 0;
}

static int rvci_fwcfg_probe(struct platform_device *pdev)
{
	struct device *dev = &pdev->dev;
	struct rvci_fwcfg *fw;
	char sig[4];
	__le32 id;
	int ret;

	fw = kzalloc(sizeof(*fw), GFP_KERNEL);
	if (!fw)
		return -ENOMEM;
	kref_init(&fw->ref);
	mutex_init(&fw->lock);
	fw->dev = dev;
	fw->cur_key = -1;

	/* "reg" from the DT node, mapped; unmapped automatically after remove(). */
	fw->base = devm_platform_ioremap_resource(pdev, 0);
	if (IS_ERR(fw->base)) {
		ret = PTR_ERR(fw->base);
		goto err;
	}

	/* Something that is not fw_cfg at this address: do not bind. */
	pio_select(fw, FW_CFG_SIGNATURE);
	pio_read(fw, sig, sizeof(sig));
	if (memcmp(sig, "QEMU", sizeof(sig))) {
		ret = dev_err_probe(dev, -ENODEV, "bad signature %*phN\n", 4, sig);
		goto err;
	}

	pio_select(fw, FW_CFG_ID);
	pio_read(fw, &id, sizeof(id));
	fw->features = le32_to_cpu(id);	/* the one little-endian item */

	ret = read_file_dir(fw);
	if (ret) {
		dev_err_probe(dev, ret, "cannot read the file directory\n");
		goto err;
	}

	fw->pio_buf = devm_kmalloc(dev, XFER_CHUNK, GFP_KERNEL);
	if (!fw->pio_buf) {
		ret = -ENOMEM;
		goto err;
	}

	if (fw->features & FW_CFG_ID_DMA) {
		ret = setup_dma(fw);
		if (ret)
			dev_warn(dev, "DMA unavailable (%d), using PIO\n", ret);
		else
			fw->dma_ok = true;
		fw->use_dma = fw->dma_ok;
	}

	platform_set_drvdata(pdev, fw);

	fw->misc.minor = MISC_DYNAMIC_MINOR;
	fw->misc.name = "rvci-fwcfg";
	fw->misc.fops = &rvci_fwcfg_fops;
	fw->misc.parent = dev;
	ret = misc_register(&fw->misc);
	if (ret)
		goto err;

	dev_info(dev, "fw_cfg at %pR: %u items, DMA %s\n",
		 platform_get_resource(pdev, IORESOURCE_MEM, 0), fw->nfiles,
		 fw->dma_ok ? "on" : "off");
	return 0;

err:
	kref_put(&fw->ref, rvci_fwcfg_release);
	return ret;
}

static void rvci_fwcfg_remove(struct platform_device *pdev)
{
	struct rvci_fwcfg *fw = platform_get_drvdata(pdev);

	/* No new opens after this... */
	misc_deregister(&fw->misc);
	/* ...and files already open stop touching the device. */
	mutex_lock(&fw->lock);
	fw->gone = true;
	mutex_unlock(&fw->lock);
	dev_info(&pdev->dev, "unbound\n");
	kref_put(&fw->ref, rvci_fwcfg_release);
}

static const struct of_device_id rvci_fwcfg_of_match[] = {
	{ .compatible = "qemu,fw-cfg-mmio" },
	{ }
};

/* Puts "of:N*T*Cqemu,fw-cfg-mmio" into modules.alias: modprobe by modalias works. */
MODULE_DEVICE_TABLE(of, rvci_fwcfg_of_match);

static struct platform_driver rvci_fwcfg_driver = {
	.probe	= rvci_fwcfg_probe,
	.remove	= rvci_fwcfg_remove,
	.driver	= {
		.name		= DRV_NAME,
		.of_match_table	= rvci_fwcfg_of_match,
		.dev_groups	= rvci_fwcfg_groups,
	},
};
module_platform_driver(rvci_fwcfg_driver);

MODULE_AUTHOR("Daniel-levsky");
MODULE_DESCRIPTION("Platform driver for QEMU fw_cfg (Device Tree, MMIO + DMA)");
MODULE_LICENSE("GPL");
