"""Boot and smoke tests for the riscv64 Buildroot image running in QEMU.

Tests run in file order and share one QEMU instance; poweroff is last.
"""
import re

import pexpect


def test_boot_chain(qemu):
    """OpenSBI ran first, then Linux started on a RISC-V machine."""
    out = qemu.boot_output
    assert "OpenSBI" in out, "no OpenSBI banner: firmware did not run"
    assert "Linux version" in out, "kernel did not start"
    assert "Run /sbin/init" in out, "init was not started"


def test_arch(console):
    out, rc = console.run("uname -m")
    assert rc == 0
    assert out.splitlines()[-1] == "riscv64"


def test_cpu_isa(console):
    out, rc = console.run("cat /proc/cpuinfo")
    assert rc == 0
    isa = re.search(r"^isa\s*:\s*(\S+)", out, re.MULTILINE)
    assert isa, f"no isa line in /proc/cpuinfo:\n{out}"
    # rv64 + at least IMAFD ("G") extensions, required by the lp64d ABI.
    assert isa.group(1).startswith("rv64imafd"), isa.group(1)


def test_rootfs_and_metadata(console):
    out, rc = console.run("cat /etc/rvci-release")
    assert rc == 0, "file from BR2_EXTERNAL post-build script is missing"
    assert "GIT_SHA=" in out
    out, rc = console.run("grep ' / ' /proc/mounts")
    assert rc == 0
    assert out.startswith("/dev/root") and " ext" in out, out


def test_network_up(console):
    out, rc = console.run("ip -4 addr show eth0")
    assert rc == 0
    # QEMU user-mode network (slirp) hands out 10.0.2.15 via DHCP.
    assert "inet 10.0.2.15/" in out, out


def test_ping_gateway(console):
    out, rc = console.run("ping -c 3 -W 5 10.0.2.2", timeout=30)
    assert rc == 0, out
    assert "0% packet loss" in out, out


def test_poweroff(qemu, console):
    qemu.sendline("poweroff")
    qemu.expect("reboot: Power down", timeout=60)
    qemu.expect(pexpect.EOF, timeout=30)
    qemu.wait()
    assert qemu.exitstatus == 0, f"QEMU exit status {qemu.exitstatus}"
