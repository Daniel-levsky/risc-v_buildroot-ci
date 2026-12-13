# Out-of-tree build against the running kernel (Buildroot uses Kbuild directly
# through its kernel-module infrastructure and ignores this file).
# The host kernel needs CONFIG_OF and a "qemu,fw-cfg-mmio" node to bind, so on
# a PC this only checks that the module compiles.
KDIR ?= /lib/modules/$(shell uname -r)/build

modules:
	$(MAKE) -C $(KDIR) M=$(CURDIR) modules

clean:
	$(MAKE) -C $(KDIR) M=$(CURDIR) clean

.PHONY: modules clean
