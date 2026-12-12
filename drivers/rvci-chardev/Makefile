# Out-of-tree build against the running kernel (Buildroot uses Kbuild directly
# through its kernel-module infrastructure and ignores this file).
KDIR ?= /lib/modules/$(shell uname -r)/build
CC   ?= cc

all: modules rvcictl

modules:
	$(MAKE) -C $(KDIR) M=$(CURDIR) modules

rvcictl: rvcictl.c rvci_chardev.h
	$(CC) -O2 -Wall -Wextra -Werror -o $@ rvcictl.c

clean:
	$(MAKE) -C $(KDIR) M=$(CURDIR) clean
	rm -f rvcictl

.PHONY: all modules clean
