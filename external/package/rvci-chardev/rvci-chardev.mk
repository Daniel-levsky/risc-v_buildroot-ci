################################################################################
#
# rvci-chardev
#
################################################################################

RVCI_CHARDEV_VERSION = 1.0.0
RVCI_CHARDEV_SITE = $(BR2_EXTERNAL_RVCI_PATH)/../drivers/rvci-chardev
RVCI_CHARDEV_SITE_METHOD = local
RVCI_CHARDEV_LICENSE = GPL-2.0
RVCI_CHARDEV_LICENSE_FILES = LICENSE

# The module itself is built by the kernel-module infrastructure (Kbuild in the
# source directory, against the kernel Buildroot just built). These commands
# add the userspace tool, cross-compiled with the target toolchain.
define RVCI_CHARDEV_BUILD_CMDS
	$(TARGET_CC) $(TARGET_CFLAGS) $(TARGET_LDFLAGS) -Wall -Wextra -Werror \
		-o $(@D)/rvcictl $(@D)/rvcictl.c
endef

define RVCI_CHARDEV_INSTALL_TARGET_CMDS
	$(INSTALL) -D -m 0755 $(@D)/rvcictl $(TARGET_DIR)/usr/bin/rvcictl
endef

# Unstripped module with debug info next to the images, for gdb on the host:
# the target gets a stripped copy (INSTALL_MOD_STRIP), which has no DWARF.
define RVCI_CHARDEV_INSTALL_DEBUG_MODULE
	$(INSTALL) -D -m 0644 $(@D)/rvci_chardev.ko $(BINARIES_DIR)/rvci_chardev.ko.debug
endef
RVCI_CHARDEV_POST_INSTALL_TARGET_HOOKS += RVCI_CHARDEV_INSTALL_DEBUG_MODULE

$(eval $(kernel-module))
$(eval $(generic-package))
