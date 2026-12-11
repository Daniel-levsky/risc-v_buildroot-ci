"""Last test file (alphabetical order): shut the system down cleanly."""
import pexpect


def test_poweroff(qemu, console):
    qemu.sendline("poweroff")
    qemu.expect("reboot: Power down", timeout=60)
    qemu.expect(pexpect.EOF, timeout=30)
    qemu.wait()
    assert qemu.exitstatus == 0, f"QEMU exit status {qemu.exitstatus}"
