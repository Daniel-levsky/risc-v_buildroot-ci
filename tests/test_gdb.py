"""Debug the running kernel with gdb through QEMU's gdbstub.

The usual way to debug a kernel module without a JTAG probe: QEMU exposes the
guest CPUs to gdb (RVCI_GDB_PORT in scripts/run-qemu.sh), the module's load
addresses come from /sys/module/<name>/sections, and its symbols from the
unstripped build-tree copy (images/rvci_chardev.ko.debug). The test stops the
guest in rvci_write(), checks the argument and return address against the
calling convention and /proc/kallsyms, and lets the guest go on.
"""
import re
from pathlib import Path

import pexpect
import pytest

from conftest import CMD_TIMEOUT

MODULE = "rvci_chardev"
GDB_PROMPT = "(gdb) "
GDB_TIMEOUT = 60
# Sections gdb needs addresses for: code, plus data for printing globals.
SECTIONS = (".text", ".rodata", ".data", ".bss")


@pytest.fixture
def module(console):
    out, rc = console.run(f"modprobe {MODULE}")
    assert rc == 0, out
    yield
    console.run(f"rmmod {MODULE}")


@pytest.fixture
def gdb(pytestconfig):
    log_dir = Path(pytestconfig.getoption("--log-dir"))
    log = open(log_dir / "gdb.log", "w", encoding="utf-8")
    child = pexpect.spawn("gdb-multiarch", ["-nx", "-q"], encoding="utf-8",
                          timeout=GDB_TIMEOUT, dimensions=(50, 250))
    child.logfile_read = log
    child.expect_exact(GDB_PROMPT)
    yield child
    if child.isalive():
        # Never leave the guest stopped: later tests use the same QEMU.
        child.sendintr()  # back to the prompt if a 'continue' is still running
        child.sendline("detach")
        child.sendline("quit")
        child.close(force=True)
    log.close()


def gdb_cmd(gdb: pexpect.spawn, cmd: str) -> str:
    gdb.sendline(cmd)
    gdb.expect_exact(GDB_PROMPT)
    # Drop the echoed command.
    return gdb.before.replace("\r", "").split("\n", 1)[-1].strip()


def section_addresses(console) -> dict[str, int]:
    out, rc = console.run(
        f"cd /sys/module/{MODULE}/sections && for s in {' '.join(SECTIONS)}; do "
        "[ -e $s ] && echo $s $(cat $s); done; cd /")
    assert rc == 0, out
    addrs = {name: int(addr, 16) for name, addr in
             (line.split() for line in out.splitlines() if line.startswith("."))}
    # 0 here means kptr_restrict hides kernel addresses.
    assert addrs.get(".text"), f"no .text address for {MODULE}: {out!r}"
    return addrs


def kallsyms(console, symbol: str) -> int:
    out, rc = console.run(f"awk '$3 == \"{symbol}\" {{ print $1 }}' /proc/kallsyms")
    assert rc == 0 and out, f"{symbol} not in /proc/kallsyms: {out!r}"
    return int(out.splitlines()[0], 16)


def test_breakpoint_in_module(console, qemu, module, gdb, arch_info, images_dir):
    ko = images_dir / f"{MODULE}.ko.debug"
    assert ko.is_file(), f"missing {ko}: built by external/package/rvci-chardev"
    addrs = section_addresses(console)
    vfs_write = kallsyms(console, "vfs_write")
    arg_reg, ret_reg = arch_info["gdb_regs"]

    for setting in ("set pagination off", "set confirm off", "set width 0"):
        gdb_cmd(gdb, setting)
    out = gdb_cmd(gdb, f"target remote 127.0.0.1:{qemu.gdb_port}")
    assert "Remote debugging using" in out, out

    # Like the kernel's lx-symbols helper: load the module's DWARF at the
    # addresses where this particular load put its sections.
    extra = " ".join(f"-s {name} {addr:#x}" for name, addr in addrs.items() if name != ".text")
    out = gdb_cmd(gdb, f"add-symbol-file {ko} {addrs['.text']:#x} {extra}")
    assert "Reading symbols" in out and "No symbol" not in out, out

    # '*' = the very first instruction, before the prologue touches registers.
    out = gdb_cmd(gdb, "break *rvci_write")
    assert re.search(r"Breakpoint 1 at 0x[0-9a-f]+: file .*rvci_chardev\.c", out), out

    gdb.sendline("continue")
    gdb.expect_exact("Continuing.")
    # write(2) of 5 bytes from the shell: stops in the module until gdb lets go.
    console.start("printf hello > /dev/rvci")
    gdb.expect(r"Breakpoint 1, (.*)\n")
    hit = gdb.match.group(1)
    gdb.expect_exact(GDB_PROMPT)
    assert "rvci_write" in hit, hit

    # Third argument of rvci_write(file, buf, count, ppos) = byte count.
    out = gdb_cmd(gdb, f"p ${arg_reg}")
    assert re.search(r"= 5$", out), f"count in {arg_reg}: {out}"

    # Return address points into the caller: vfs_write() calls f_op->write.
    out = gdb_cmd(gdb, f"p/x ${ret_reg}")
    ret = int(re.search(r"= (0x[0-9a-f]+)", out).group(1), 16)
    assert 0 < ret - vfs_write < 0x1000, \
        f"return address {ret:#x} is not in vfs_write ({vfs_write:#x})"

    out = gdb_cmd(gdb, "bt 1")
    assert re.search(r"#0 .*rvci_write .* at .*rvci_chardev\.c:\d+", out), out

    gdb_cmd(gdb, "delete")
    out = gdb_cmd(gdb, "detach")
    assert "Detaching" in out or "detached" in out, out
    gdb.sendline("quit")
    gdb.expect(pexpect.EOF)

    # The guest went on: the write finished and the data is in the FIFO.
    out, rc = console.finish(timeout=CMD_TIMEOUT)
    assert rc == 0, out
    out, rc = console.run("dd if=/dev/rvci bs=64 count=1 2>/dev/null && echo")
    assert rc == 0 and out == "hello", out
