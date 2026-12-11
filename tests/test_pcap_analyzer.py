"""On-target tests for our own package: pcap-analyzer cross-compiled for the target.

1. The known sample capture gives exactly the expected statistics.
2. Live traffic captured with tcpdump inside the guest is analysed correctly.
"""
import json

SAMPLE = "/usr/share/pcap-analyzer/sample.pcap"
EXPECTED = "/usr/share/pcap-analyzer/sample_expected.json"


def analyze(console, path):
    out, rc = console.run(f"pcap-analyzer --json --top 10 {path}", timeout=60)
    assert rc == 0, out
    return json.loads(out)


def test_binary_is_cross_compiled(console, arch_info):
    out, rc = console.run("pcap-analyzer --help")
    assert rc == 0 and "usage: pcap-analyzer" in out
    # ELF header: e_machine at offset 18 (little-endian): 0xf3 = EM_RISCV, 0xb7 = EM_AARCH64.
    out, rc = console.run("od -An -tx1 -j18 -N2 /usr/bin/pcap-analyzer")
    assert rc == 0 and out.split() == [arch_info["elf_machine"], "00"], out


def test_sample_capture_statistics(console):
    expected_raw, rc = console.run(f"cat {EXPECTED}")
    assert rc == 0
    expected = json.loads(expected_raw)
    got = analyze(console, SAMPLE)

    for key in ("packets", "flows", "malformed", "vlan_tagged", "duration_s"):
        assert got[key] == expected[key], key
    assert {k: v["packets"] for k, v in got["network"].items()} == expected["network"]
    assert {k: v["packets"] for k, v in got["transport"].items()} == expected["transport"]
    assert got["top_ports"][0]["service"] == expected["top_port"]


def test_live_capture_of_ping(console):
    # Capture the ICMP of 5 pings (5 requests + 5 replies), stop after 6 packets.
    cmd = ("(tcpdump -i eth0 -n -c 6 -w /tmp/live.pcap icmp 2>/dev/null & "
           "sleep 3; ping -c 5 -W 5 10.0.2.2 >/dev/null; wait)")
    out, rc = console.run(cmd, timeout=120)
    assert rc == 0, out

    got = analyze(console, "/tmp/live.pcap")
    assert got["packets"] == 6
    assert got["transport"]["icmp"]["packets"] == 6
    assert got["malformed"] == 0
    sources = {s["address"] for s in got["top_sources"]}
    assert sources == {"10.0.2.15", "10.0.2.2"}, sources


def test_rejects_non_pcap_file(console):
    out, rc = console.run("pcap-analyzer /etc/hostname")
    assert rc == 2, out
    assert "not a pcap file" in out or "too short" in out
