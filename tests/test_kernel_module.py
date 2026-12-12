"""Our own kernel module on the target: rvci_chardev (drivers/rvci-chardev).

The module builds out of tree against the image's kernel, so loading it at all
checks the build (vermagic, symbols). Then the tests go through the driver's
contract: the FIFO order, blocking and non-blocking read and write, poll, ioctl,
the bufsize parameter and a clean unload. rvcictl covers what a shell cannot
(ioctl, poll, O_NONBLOCK).
"""
import pytest

MODULE = "rvci_chardev"
DEV = "/dev/rvci"


def kv(out: str) -> dict:
    """Parse rvcictl's key=value lines."""
    return dict(line.split("=", 1) for line in out.splitlines() if "=" in line)


def load(console, params: str = ""):
    out, rc = console.run(f"modprobe {MODULE} {params}".strip())
    assert rc == 0, out


def unload(console):
    out, rc = console.run(f"rmmod {MODULE}")
    assert rc == 0, out


def stats(console) -> dict:
    out, rc = console.run("rvcictl stats")
    assert rc == 0, out
    return {k: int(v) for k, v in kv(out).items()}


@pytest.fixture
def rvci(console):
    """The module loaded with defaults and an empty FIFO; unloaded afterwards."""
    load(console)
    out, rc = console.run("rvcictl reset")
    assert rc == 0, out
    yield console
    unload(console)


def test_module_loads_and_creates_device(console):
    load(console)
    try:
        out, rc = console.run(f"grep -w {MODULE} /proc/modules")
        assert rc == 0, "module not in /proc/modules"
        out, rc = console.run(f"test -c {DEV} && echo chardev")
        assert out == "chardev", f"{DEV} missing or not a character device"
        out, _ = console.run("dmesg | grep 'rvci_chardev: /dev/rvci ready' | tail -n 1")
        assert "FIFO 4096 bytes" in out, out
        # Read-only parameter exported in sysfs.
        out, rc = console.run(f"cat /sys/module/{MODULE}/parameters/bufsize")
        assert rc == 0 and out == "4096", out
        # Built against this very kernel: its vermagic is `uname -r` (with -rvci).
        out, rc = console.run(
            f"tr '\\0' '\\n' < $(find /lib/modules -name {MODULE}.ko) | grep '^vermagic='")
        release, _ = console.run("uname -r")
        assert rc == 0 and out.split("=", 1)[1].split()[0] == release, out
    finally:
        unload(console)


def test_data_comes_out_in_order(rvci):
    out, rc = rvci.run(f"printf 'first-' > {DEV} && printf 'second' > {DEV}")
    assert rc == 0, out
    st = stats(rvci)
    assert (st["used"], st["writes"], st["bytes_written"]) == (12, 2, 12)

    # No trailing newline in the data: echo ends the line for the console parser.
    out, rc = rvci.run(f"dd if={DEV} bs=64 count=1 2>/dev/null && echo")
    assert rc == 0 and out == "first-second", out
    st = stats(rvci)
    assert (st["used"], st["reads"], st["bytes_read"]) == (0, 1, 12)


def test_nonblocking_read_on_empty_fifo(rvci):
    out, rc = rvci.run("rvcictl nb-read")
    assert rc == 0 and kv(out) == {"error": "EAGAIN"}, out


def test_blocking_read_waits_for_a_writer(rvci):
    # The reader must sleep (still alive a second later), then wake on write.
    out, rc = rvci.run(
        f"dd if={DEV} of=/tmp/rvci.out bs=64 count=1 2>/dev/null & pid=$!; "
        "sleep 1; kill -0 $pid && echo still-blocked; "
        f"printf wake-up > {DEV}; wait $pid; cat /tmp/rvci.out; echo",
        timeout=60,
    )
    assert rc == 0, out
    assert out.splitlines() == ["still-blocked", "wake-up"], out


def test_poll_reports_readable_and_writable(rvci):
    assert kv(rvci.run("rvcictl poll")[0]) == {"readable": "0", "writable": "1"}
    rvci.run(f"printf x > {DEV}")
    assert kv(rvci.run("rvcictl poll")[0]) == {"readable": "1", "writable": "1"}


def test_full_fifo_with_bufsize_parameter(console):
    # 1000 is rounded up to a power of two: kfifo indices wrap with a bit mask.
    load(console, "bufsize=1000")
    try:
        assert stats(console)["size"] == 1024
        out, rc = console.run("rvcictl fill")
        assert rc == 0 and kv(out) == {"written": "1024", "stop": "EAGAIN"}, out
        assert kv(console.run("rvcictl poll")[0]) == {"readable": "1", "writable": "0"}

        out, rc = console.run("rvcictl reset")
        assert rc == 0, out
        st = stats(console)
        assert (st["used"], st["bytes_written"]) == (0, 0)
    finally:
        unload(console)


def test_invalid_bufsize_is_rejected(console):
    out, rc = console.run(f"modprobe {MODULE} bufsize=0")
    assert rc != 0, "module accepted bufsize=0"
    out, rc = console.run(f"grep -w {MODULE} /proc/modules")
    assert rc != 0, "module stayed loaded after a failed init"


def test_unload_removes_device(console):
    load(console)
    unload(console)
    out, rc = console.run(f"test -e {DEV}")
    assert rc != 0, f"{DEV} still exists after rmmod"
    out, _ = console.run("dmesg | tail -n 5")
    assert "rvci_chardev: unloaded" in out, out
