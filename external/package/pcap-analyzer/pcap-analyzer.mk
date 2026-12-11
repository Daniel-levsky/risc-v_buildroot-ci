################################################################################
#
# pcap-analyzer
#
################################################################################

PCAP_ANALYZER_VERSION = 1.0.0
# Source lives in this repository, so it is used directly instead of a tarball.
PCAP_ANALYZER_SITE = $(BR2_EXTERNAL_RVCI_PATH)/../apps/pcap-analyzer
PCAP_ANALYZER_SITE_METHOD = local
PCAP_ANALYZER_LICENSE = MIT
PCAP_ANALYZER_LICENSE_FILES = LICENSE

# Unit tests run on the build host (make unit); the target gets only the tool.
PCAP_ANALYZER_CONF_OPTS = -DPCAP_ANALYZER_BUILD_TESTS=OFF

ifeq ($(BR2_PACKAGE_PCAP_ANALYZER_SAMPLE),y)
define PCAP_ANALYZER_INSTALL_SAMPLE
	$(INSTALL) -D -m 0644 $(@D)/tests/data/sample.pcap \
		$(TARGET_DIR)/usr/share/pcap-analyzer/sample.pcap
	$(INSTALL) -D -m 0644 $(@D)/tests/data/sample_expected.json \
		$(TARGET_DIR)/usr/share/pcap-analyzer/sample_expected.json
endef
PCAP_ANALYZER_POST_INSTALL_TARGET_HOOKS += PCAP_ANALYZER_INSTALL_SAMPLE
endif

$(eval $(cmake-package))
