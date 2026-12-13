################################################################################
#
# rvci-fwcfg
#
################################################################################

RVCI_FWCFG_VERSION = 1.0.0
RVCI_FWCFG_SITE = $(BR2_EXTERNAL_RVCI_PATH)/../drivers/rvci-fwcfg
RVCI_FWCFG_SITE_METHOD = local
RVCI_FWCFG_LICENSE = GPL-2.0
RVCI_FWCFG_LICENSE_FILES = LICENSE

# Only a kernel module: Kbuild in the source directory, built against the
# kernel Buildroot just built. depmod then adds its "of:" alias to
# modules.alias on the target.
$(eval $(kernel-module))
$(eval $(generic-package))
