"""Boot and smoke tests for the Buildroot image running in QEMU (riscv64 or aarch64).

Tests share one QEMU instance (session fixture). pytest runs files in
alphabetical order: test_boot -> test_pcap_analyzer -> test_shutdown (poweroff).
"""
import re


def test_boot_chain(qemu, arch):
    """riscv64: OpenSBI ran first; then (both arches) Linux started and ran init."""
    out = qemu.boot_output
    if arch == "riscv64":
        assert "OpenSBI" in out, "no OpenSBI banner: firmware did not run"
    assert "Linux version" in out, "kernel did not start"
    assert "Run /sbin/init" in out, "init was not started"


def test_arch(console, arch_info):
    out, rc = console.run("uname -m")
    assert rc == 0
    assert out.splitlines()[-1] == arch_info["uname"]


def test_cpu_features(console, arch):
    out, rc = console.run("cat /proc/cpuinfo")
    assert rc == 0
    if arch == "riscv64":
        isa = re.search(r"^isa\s*:\s*(\S+)", out, re.MULTILINE)
        assert isa, f"no isa line in /proc/cpuinfo:\n{out}"
        # rv64 + at least IMAFD ("G") extensions, required by the lp64d ABI.
        assert isa.group(1).startswith("rv64imafd"), isa.group(1)
    else:
        # ARMv8 CPU (cortex-a53) with floating point and SIMD (NEON).
        assert re.search(r"^CPU architecture\s*:\s*8", out, re.MULTILINE), out
        feats = re.search(r"^Features\s*:\s*(.+)$", out, re.MULTILINE)
        assert feats and {"fp", "asimd"} <= set(feats.group(1).split()), out


def test_rootfs_and_metadata(console, arch):
    out, rc = console.run("cat /etc/rvci-release")
    assert rc == 0, "file from BR2_EXTERNAL post-build script is missing"
    assert "GIT_SHA=" in out
    # Buildroot calls riscv64 "riscv" in BR2_ARCH.
    assert f"ARCH={'riscv' if arch == 'riscv64' else arch}" in out, out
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
