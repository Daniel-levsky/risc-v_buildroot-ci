#!/usr/bin/env python3
"""Record a terminal demo: boot the image in QEMU, run a few commands, run the tests.

    scripts/record-demo.py [--arch riscv64] [--images-dir DIR] [--out docs/demo.cast]

Writes an asciicast v2 file (https://docs.asciinema.org/manual/asciicast/v2/).
`agg docs/demo.cast docs/demo.gif` turns it into the GIF shown in the README.

Everything on screen is real output of the image: the script drives the serial
console with pexpect, the same way the tests do. Only the host prompt ("$ make run")
is typed by the script. Pauses longer than MAX_IDLE (waiting for TCG emulation)
are shortened, so the recording stays short without speeding up the output itself.
"""
import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path

import pexpect

ROOT = Path(__file__).resolve().parent.parent
WIDTH, HEIGHT = 100, 30
MAX_IDLE = 0.8          # longest pause kept in the recording, seconds
TYPE_DELAY = 0.05       # per character, for typed commands
PROMPT = "# "
BOOT_TIMEOUT = int(os.environ.get("RVCI_BOOT_TIMEOUT", "300"))

# Commands typed in the guest. Short output on purpose: the GIF is 30 lines tall.
GUEST_COMMANDS = [
    "cat /etc/rvci-release",
    "uname -a",
    "grep -m1 isa /proc/cpuinfo",
    "modprobe rvci_chardev",  # the kernel prints its pr_info() to the console
    'echo "hello from $(uname -m)" > /dev/rvci && rvcictl stats',
    "dd if=/dev/rvci bs=64 count=1 2>/dev/null",
    "pcap-analyzer /usr/share/pcap-analyzer/sample.pcap | head -12",
]

# A short, representative test run: boot chain and the kernel module.
TEST_FILES = ["tests/test_boot.py", "tests/test_kernel_module.py"]


class Cast:
    """asciicast v2 writer with a virtual clock: long real pauses are capped."""

    def __init__(self):
        self.events: list[list] = []
        self.t = 0.0
        self.last = time.monotonic()

    def _tick(self) -> None:
        now = time.monotonic()
        self.t += min(now - self.last, MAX_IDLE)
        self.last = now

    # pexpect calls write()/flush() on logfile_read with everything the child prints.
    def write(self, data: str) -> None:
        self._tick()
        self.events.append([round(self.t, 3), "o", data])

    def flush(self) -> None:
        pass

    def pause(self, seconds: float) -> None:
        self._tick()
        self.t += seconds

    def clear(self) -> None:
        self._tick()
        self.events.append([round(self.t, 3), "o", "\x1b[2J\x1b[H"])

    def type_host(self, text: str) -> None:
        """Fake a host shell prompt and typing (no real host shell is recorded)."""
        self._tick()
        self.events.append([round(self.t, 3), "o", "\x1b[1;32m$\x1b[0m "])
        for ch in text:
            self.t += TYPE_DELAY
            self.events.append([round(self.t, 3), "o", ch])
        self.t += 0.3
        self.events.append([round(self.t, 3), "o", "\r\n"])
        self.last = time.monotonic()

    def save(self, path: Path, title: str) -> None:
        header = {"version": 2, "width": WIDTH, "height": HEIGHT, "title": title,
                  "env": {"TERM": "xterm-256color", "SHELL": "/bin/sh"}}
        with open(path, "w", encoding="utf-8") as f:
            f.write(json.dumps(header) + "\n")
            for event in self.events:
                f.write(json.dumps(event, ensure_ascii=False) + "\n")


def type_guest(child: pexpect.spawn, cmd: str) -> None:
    """Send a command one character at a time; the guest's echo is what gets recorded."""
    for ch in cmd:
        child.send(ch)
        time.sleep(TYPE_DELAY)
    child.send("\r")


def boot_and_explore(cast: Cast, arch: str, images: Path) -> None:
    cast.type_host(f"make run RVCI_ARCH={arch}")
    child = pexpect.spawn(str(ROOT / "scripts" / "run-qemu.sh"), [arch, str(images)],
                          dimensions=(HEIGHT, WIDTH), encoding="utf-8",
                          codec_errors="replace", timeout=BOOT_TIMEOUT)
    child.logfile_read = cast
    try:
        child.expect("login:")
        cast.pause(0.5)
        type_guest(child, "root")
        child.expect_exact(PROMPT, timeout=60)
        for cmd in GUEST_COMMANDS:
            cast.pause(0.6)
            type_guest(child, cmd)
            child.expect_exact(PROMPT, timeout=60)
        cast.pause(1.0)
        type_guest(child, "poweroff")
        child.expect(pexpect.EOF, timeout=120)
    finally:
        if child.isalive():
            child.terminate(force=True)


def run_tests(cast: Cast, arch: str, images: Path) -> int:
    cast.pause(1.5)
    cast.clear()
    cast.type_host(f"make test RVCI_ARCH={arch}   # demo: boot and kernel module tests only")
    with tempfile.TemporaryDirectory() as logs:
        child = pexpect.spawn(sys.executable,
                              ["-m", "pytest", *TEST_FILES, f"--arch={arch}",
                               f"--images-dir={images}", f"--log-dir={logs}",
                               "-v", "--color=yes", "-p", "no:cacheprovider"],
                              cwd=str(ROOT), dimensions=(HEIGHT, WIDTH),
                              env={**os.environ, "COLUMNS": str(WIDTH), "TERM": "xterm-256color"},
                              encoding="utf-8", codec_errors="replace", timeout=BOOT_TIMEOUT * 2)
        child.logfile_read = cast
        child.expect(pexpect.EOF)
        child.close()
    cast.pause(3.0)  # hold the final summary on screen
    return child.exitstatus or 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--arch", default="riscv64")
    ap.add_argument("--images-dir", type=Path, default=None)
    ap.add_argument("--out", type=Path, default=ROOT / "docs" / "demo.cast")
    ap.add_argument("--no-tests", action="store_true", help="record only the boot part")
    args = ap.parse_args()
    images = args.images_dir or ROOT / "output" / args.arch / "images"

    cast = Cast()
    boot_and_explore(cast, args.arch, images)
    rc = 0 if args.no_tests else run_tests(cast, args.arch, images)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    cast.save(args.out, f"risc-v_buildroot-ci: {args.arch} in QEMU")
    print(f"record-demo: {args.out} ({cast.t:.0f} s, {len(cast.events)} events)")
    return rc


if __name__ == "__main__":
    sys.exit(main())
