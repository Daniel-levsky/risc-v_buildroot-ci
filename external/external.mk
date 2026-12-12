# Include .mk files of own packages.
include $(sort $(wildcard $(BR2_EXTERNAL_RVCI_PATH)/package/*/*.mk))
