# Include .mk files of own packages (none yet).
include $(sort $(wildcard $(BR2_EXTERNAL_RVCI_PATH)/package/*/*.mk))
