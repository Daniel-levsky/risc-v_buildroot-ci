"""Kernel panic: the crash is reported on the console and the board recovers by itself.

On a device nobody is watching, a panic must not leave it hanging: with
kernel.panic=N the kernel resets the machine after N seconds, and it has to boot
back to a login prompt. The test crashes its own QEMU (not the shared session
one) with SysRq 'c' and checks the panic report, the reset and the second boot.
"""
import os
from pathlib import Path

import pexpect

from conftest import ARCHES, BOOT_TIMEOUT, CMD_TIMEOUT, PROMPT, ROOT, Console

PANIC = "Kernel panic - not syncing"


def boot_to_shell(child: pexpect.spawn) -> Console:
    child.expect("login:", timeout=BOOT_TIMEOUT)
    child.sendline("root")
    child.expect_exact(PROMPT, timeout=CMD_TIMEOUT)
    con = Console(child)
    con.run("stty cols 200 2>/dev/null; export TERM=dumb")
    return con


def test_panic_reboots_and_system_comes_back(pytestconfig, arch, images_dir):
    log_dir = Path(pytestconfig.getoption("--log-dir"))
    log = open(log_dir / "panic.log", "w", encoding="utf-8", errors="replace")
    env = {k: v for k, v in os.environ.items() if k not in ("RVCI_SSH_PORT", "RVCI_GDB_PORT")}
    child = pexpect.spawn(str(ROOT / "scripts" / "run-qemu.sh"), [arch, str(images_dir)],
                          env=env, encoding="utf-8", codec_errors="replace",
                          timeout=BOOT_TIMEOUT)
    child.logfile_read = log
    try:
        con = boot_to_shell(child)
        out, rc = con.run("echo 1 > /proc/sys/kernel/panic && cat /proc/sys/kernel/panic")
        assert rc == 0 and out == "1", out

        # The shell never gets to print a prompt again: wait for the kernel instead.
        child.sendline("echo c > /proc/sysrq-trigger")
        child.expect_exact("sysrq: Trigger a crash", timeout=CMD_TIMEOUT)
        child.expect_exact(PANIC, timeout=CMD_TIMEOUT)
        child.expect_exact("Rebooting in 1 seconds", timeout=CMD_TIMEOUT)
        report = child.before
        # Stack trace with symbol names (CONFIG_KALLSYMS) through the SysRq code.
        # Not sysrq_handle_crash itself: it ends in a call to panic(), which never
        # returns, so the compiler puts nothing after that call. The saved return
        # address then points past the end of the function and is printed as the
        # next symbol (on riscv64: sysrq_reset_seq_param_set+0x0).
        assert "__handle_sysrq" in report and "panic+" in report, report[-3000:]
        assert "Call trace:" in report or "Call Trace:" in report, report[-3000:]

        # The machine reset: the boot starts over from its first stage.
        first_stage = ARCHES[arch]["stages"][0]
        child.expect_exact(first_stage, timeout=BOOT_TIMEOUT)
        con = boot_to_shell(child)
        # A fresh kernel: the runtime setting is gone, the uptime starts at zero.
        out, rc = con.run("cat /proc/sys/kernel/panic")
        assert rc == 0 and out == "0", out
        out, rc = con.run("cut -d. -f1 /proc/uptime")
        assert rc == 0 and int(out) < BOOT_TIMEOUT, out
    finally:
        if child.isalive():
            child.terminate(force=True)
        log.close()
