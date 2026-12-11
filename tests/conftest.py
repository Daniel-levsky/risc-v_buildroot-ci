"""Fixtures: boot the image in QEMU once per session and log in over the serial console."""
import os
import re
import socket
from pathlib import Path

import pexpect
import pytest

ROOT = Path(__file__).resolve().parent.parent
PROMPT = "# "
# Without KVM (TCG emulation) the boot takes 10-60 s depending on the host.
BOOT_TIMEOUT = int(os.environ.get("RVCI_BOOT_TIMEOUT", "300"))
CMD_TIMEOUT = int(os.environ.get("RVCI_CMD_TIMEOUT", "30"))


# Per-architecture facts the tests check against.
ARCHES = {
    "riscv64": {"uname": "riscv64", "elf_machine": "f3", "images": ("fw_jump.bin", "u-boot.bin", "rootfs.ext2")},
    "aarch64": {"uname": "aarch64", "elf_machine": "b7", "images": ("Image", "rootfs.ext2")},
}


def pytest_collection_modifyitems(items):
    """test_shutdown powers the guest off, so it always runs last."""
    items.sort(key=lambda item: item.module.__name__ == "test_shutdown")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def pytest_addoption(parser):
    parser.addoption("--arch", default="riscv64", choices=sorted(ARCHES))
    parser.addoption("--images-dir", default=None,
                     help="default: output/<arch>/images")
    parser.addoption("--log-dir", default=str(ROOT / "reports"))


class Console:
    """Thin wrapper around a pexpect session on the QEMU serial console."""

    def __init__(self, child: pexpect.spawn):
        self.child = child

    def run(self, cmd: str, timeout: int = CMD_TIMEOUT) -> tuple[str, int]:
        """Run a shell command, return (output, exit_code)."""
        marker = "__RC__"
        self.child.sendline(f"{cmd}; echo {marker}$?")
        # The echo of our own command also contains the marker text, so match
        # the marker followed by digits at the start of a line.
        self.child.expect(rf"\n{marker}(\d+)\r*\n", timeout=timeout)
        rc = int(self.child.match.group(1))
        out = self.child.before
        self.child.expect_exact(PROMPT, timeout=timeout)
        # Drop the echoed command line.
        lines = out.replace("\r", "").split("\n")[1:]
        return "\n".join(lines).strip(), rc


@pytest.fixture(scope="session")
def arch(pytestconfig) -> str:
    return pytestconfig.getoption("--arch")


@pytest.fixture(scope="session")
def arch_info(arch) -> dict:
    return ARCHES[arch]


@pytest.fixture(scope="session")
def images_dir(pytestconfig, arch) -> Path:
    opt = pytestconfig.getoption("--images-dir")
    path = Path(opt) if opt else ROOT / "output" / arch / "images"
    for name in ARCHES[arch]["images"]:
        if not (path / name).is_file():
            pytest.exit(f"missing {path / name}: run 'make build' first", returncode=2)
    return path


@pytest.fixture(scope="session")
def qemu(pytestconfig, arch, images_dir):
    """Start QEMU, wait for the login prompt and yield the raw pexpect child."""
    log_dir = Path(pytestconfig.getoption("--log-dir"))
    log_dir.mkdir(parents=True, exist_ok=True)
    logfile = open(log_dir / "boot.log", "w", encoding="utf-8", errors="replace")

    # QEMU forwards this host port to the guest's sshd (tests/test_ssh.py).
    ssh_port = free_port()
    child = pexpect.spawn(
        str(ROOT / "scripts" / "run-qemu.sh"),
        [arch, str(images_dir)],
        env={**os.environ, "RVCI_SSH_PORT": str(ssh_port)},
        encoding="utf-8",
        codec_errors="replace",
        timeout=BOOT_TIMEOUT,
    )
    child.logfile_read = logfile
    child.ssh_port = ssh_port
    child.boot_output = ""
    try:
        child.expect("login:", timeout=BOOT_TIMEOUT)
        child.boot_output = child.before
        yield child
    finally:
        if child.isalive():
            child.terminate(force=True)
        logfile.close()


@pytest.fixture(scope="session")
def console(qemu) -> Console:
    qemu.sendline("root")
    qemu.expect_exact(PROMPT, timeout=CMD_TIMEOUT)
    # Predictable output: no colours, wide terminal so lines don't wrap.
    con = Console(qemu)
    con.run("stty cols 200 2>/dev/null; export TERM=dumb")
    return con


def strip_ansi(text: str) -> str:
    return re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", text)
