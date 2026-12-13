"""Our own platform driver on the target: rvci_fwcfg (drivers/rvci-fwcfg).

The device is real for the guest: QEMU's fw_cfg, described in the Device Tree
that QEMU generates for the "virt" machine. The host passes a random token and
a 64 KiB random blob through it (conftest.py, -fw_cfg); the guest reads them
back through the driver over both paths, PIO and DMA, and the tests compare
them with what the host sent. Along the way: matching by "compatible", modalias
and modules.alias, sysfs attributes, unbind/bind, and an unbind while the
device file is still open.
"""
import pytest

MODULE = "rvci_fwcfg"
COMPATIBLE = "qemu,fw-cfg-mmio"
DEV = "/dev/rvci-fwcfg"
DRV_DIR = f"/sys/bus/platform/drivers/{MODULE}"


def run(console, cmd: str) -> tuple[str, int]:
    """console.run(), also for output without a final newline (cat of the token,
    tr -d '\\n'): the console's exit-code marker must start a line of its own."""
    return console.run(f"{cmd}; rc=$?; echo; (exit $rc)")


def sh(console, cmd: str) -> str:
    out, rc = run(console, cmd)
    assert rc == 0, f"{cmd!r} failed ({rc}): {out}"
    return out


def kv(out: str) -> dict:
    return {k: int(v) for k, v in (line.split("=", 1) for line in out.splitlines() if "=" in line)}


@pytest.fixture(scope="module")
def platdev(console) -> str:
    """Name of the platform device the kernel created from the DT node, e.g. 10100000.fw-cfg."""
    # "if" rather than "grep && echo": the loop's status must not be the last grep's.
    out = sh(console, "for d in /sys/bus/platform/devices/*; do "
                      f"if grep -qs '{COMPATIBLE}' $d/of_node/compatible; then echo ${{d##*/}}; fi; done")
    names = out.split()
    assert len(names) == 1, f"expected one {COMPATIBLE} device, got {names}"
    return names[0]


@pytest.fixture
def fwcfg(console, qemu, platdev):
    """The driver loaded and bound; yields (console, sysfs dir, host data). Unloaded afterwards."""
    sh(console, f"modprobe {MODULE}")
    sysdir = f"/sys/bus/platform/devices/{platdev}"
    yield console, sysdir, qemu.fwcfg
    # A test may leave it unbound; rmmod works either way.
    sh(console, f"rmmod {MODULE}")


def read_item(console, sysdir: str, name: str, dma: bool, cmd: str = f"cat {DEV}") -> str:
    """Choose PIO or DMA, select the item, run cmd on the device file."""
    sh(console, f"echo {int(dma)} > {sysdir}/use_dma")
    sh(console, f"echo {name} > {sysdir}/select")
    return sh(console, cmd)


def test_device_tree_has_node_and_no_driver_yet(console, platdev):
    # The node QEMU generated: compatible and a register window.
    node = sh(console, f"readlink -f /sys/bus/platform/devices/{platdev}/of_node")
    assert node.startswith("/sys/firmware/devicetree/base/fw-cfg@"), node
    reg = sh(console, f"od -An -tx1 {node}/reg | tr -d ' \\n'")
    assert len(reg) == 32, f"reg should be <addr size> in 2+2 cells: {reg}"
    # Nothing bound before our module: the stock qemu_fw_cfg is off (linux.fragment).
    _, rc = run(console, f"test -e /sys/bus/platform/devices/{platdev}/driver")
    assert rc != 0, "some driver already bound to fw_cfg"


def test_modalias_loads_our_module(console, platdev):
    """What udev/mdev do on hotplug: modprobe the device's modalias."""
    alias = sh(console, f"cat /sys/bus/platform/devices/{platdev}/modalias")
    assert alias.startswith("of:N") and alias.endswith(f"C{COMPATIBLE}"), alias
    sh(console, f"grep '{COMPATIBLE}' /lib/modules/$(uname -r)/modules.alias")
    sh(console, f"modprobe '{alias}'")
    try:
        sh(console, f"grep -w {MODULE} /proc/modules")
        driver = sh(console, f"readlink /sys/bus/platform/devices/{platdev}/driver")
        assert driver.endswith(f"/{MODULE}"), driver
    finally:
        sh(console, f"rmmod {MODULE}")


def test_probe_reads_signature_and_directory(fwcfg, platdev):
    console, sysdir, host = fwcfg
    assert sh(console, f"cat {sysdir}/signature") == "QEMU"
    # QEMU on virt always offers DMA.
    assert sh(console, f"cat {sysdir}/features") == "traditional dma"
    assert sh(console, f"cat {sysdir}/use_dma") == "1"
    assert sh(console, f"test -c {DEV} && echo ok") == "ok"
    # The host's items are in the directory with their sizes.
    files = {line.split()[2]: int(line.split()[1])
             for line in sh(console, f"cat {sysdir}/files").splitlines()}
    assert files.get("opt/rvci/token") == len(host["token"]), files
    assert files.get("opt/rvci/blob") == host["blob_size"], files
    msg = sh(console, f"dmesg | grep '{MODULE} {platdev}: fw_cfg at' | tail -n 1")
    assert "DMA on" in msg, msg


@pytest.mark.parametrize("dma", [False, True], ids=["pio", "dma"])
def test_token_from_host(fwcfg, dma):
    console, sysdir, host = fwcfg
    assert read_item(console, sysdir, "opt/rvci/token", dma) == host["token"]


@pytest.mark.parametrize("dma", [False, True], ids=["pio", "dma"])
def test_blob_checksum_matches_host(fwcfg, dma):
    console, sysdir, host = fwcfg
    before = kv(sh(console, f"cat {sysdir}/stats"))
    out = read_item(console, sysdir, "opt/rvci/blob", dma, cmd=f"sha256sum {DEV}")
    assert out.split()[0] == host["blob_sha256"]
    after = kv(sh(console, f"cat {sysdir}/stats"))
    # The bytes really went the chosen way.
    path, other = ("dma_bytes", "pio_bytes") if dma else ("pio_bytes", "dma_bytes")
    assert after[path] - before[path] == host["blob_size"]
    assert after[other] == before[other]


@pytest.mark.parametrize("dma", [False, True], ids=["pio", "dma"])
def test_read_at_offset(fwcfg, dma):
    """lseek + read: the driver re-selects and skips (DMA: one SKIP operation)."""
    console, sysdir, host = fwcfg
    token = host["token"]
    out = read_item(console, sysdir, "opt/rvci/token", dma,
                    cmd=f"dd if={DEV} bs=1 skip=10 count=8 2>/dev/null")
    assert out == token[10:18]


def test_unknown_item_and_no_selection(fwcfg):
    console, sysdir, _ = fwcfg
    # Freshly loaded: nothing selected yet, read() says ENOENT.
    out, rc = run(console, f"cat {DEV}")
    assert rc != 0 and "No such file or directory" in out, out
    out, rc = run(console, f"echo opt/rvci/missing > {sysdir}/select")
    assert rc != 0, "selecting a missing item must fail"


def test_unbind_and_bind(fwcfg, platdev):
    console, sysdir, host = fwcfg
    sh(console, f"echo {platdev} > {DRV_DIR}/unbind")
    _, rc = run(console, f"test -e {DEV}")
    assert rc != 0, f"{DEV} still there after unbind"
    _, rc = run(console, f"test -e {sysdir}/select")
    assert rc != 0, "driver attributes still there after unbind"
    sh(console, f"echo {platdev} > {DRV_DIR}/bind")
    # probe() ran again from scratch: nothing selected, data still readable.
    assert sh(console, f"cat {sysdir}/select") == ""
    assert read_item(console, sysdir, "opt/rvci/token", True) == host["token"]


def test_unbind_while_file_is_open(fwcfg, platdev):
    """remove() with an open file: reads fail cleanly, no oops, rebinding works."""
    console, sysdir, host = fwcfg
    sh(console, f"echo opt/rvci/token > {sysdir}/select")
    lines_before = int(sh(console, "dmesg | wc -l"))
    sh(console, f"exec 3<{DEV}")
    try:
        sh(console, f"echo {platdev} > {DRV_DIR}/unbind")
        # Busybox dd reports the read error and exits non-zero.
        out, rc = run(console, "dd bs=4 count=1 <&3")
        assert rc != 0, f"read after unbind succeeded: {out}"
        assert "No such device" in out, out
    finally:
        run(console, "exec 3<&-")
    dmesg = sh(console, f"dmesg | tail -n +{lines_before + 1}")
    assert f"{MODULE} {platdev}: unbound" in dmesg, dmesg
    for bad in ("BUG:", "Oops", "WARNING:", "Unable to handle"):
        assert bad not in dmesg, dmesg
    sh(console, f"echo {platdev} > {DRV_DIR}/bind")
    assert read_item(console, sysdir, "opt/rvci/token", False) == host["token"]
