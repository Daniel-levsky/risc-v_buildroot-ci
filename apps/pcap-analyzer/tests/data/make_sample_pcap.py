#!/usr/bin/env python3
"""Generate tests/data/sample.pcap: a small deterministic capture with known contents.

Standard library only. The expected statistics are in sample_expected.json and are
checked by the CTest suite on the host and by pytest inside the RISC-V image.

    python3 make_sample_pcap.py [OUTPUT]
"""
import struct
import sys
from pathlib import Path

ETH_IPV4, ETH_ARP, ETH_VLAN, ETH_IPV6 = 0x0800, 0x0806, 0x8100, 0x86DD
MAC_A = bytes.fromhex("525400123456")
MAC_B = bytes.fromhex("525500000002")
BCAST = b"\xff" * 6


def ip4(addr: str) -> bytes:
    return bytes(int(x) for x in addr.split("."))


def checksum(data: bytes) -> int:
    if len(data) % 2:
        data += b"\0"
    s = sum(struct.unpack(f"!{len(data) // 2}H", data))
    while s >> 16:
        s = (s & 0xFFFF) + (s >> 16)
    return ~s & 0xFFFF


def ipv4(src: str, dst: str, proto: int, payload: bytes, ident: int = 1) -> bytes:
    hdr = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(payload), ident, 0x4000, 64,
                      proto, 0, ip4(src), ip4(dst))
    hdr = hdr[:10] + struct.pack("!H", checksum(hdr)) + hdr[12:]
    return hdr + payload


def ipv6(src: bytes, dst: bytes, next_header: int, payload: bytes) -> bytes:
    return struct.pack("!IHBB", 6 << 28, len(payload), next_header, 255) + src + dst + payload


def udp(sport: int, dport: int, payload: bytes) -> bytes:
    return struct.pack("!HHHH", sport, dport, 8 + len(payload), 0) + payload


def tcp(sport: int, dport: int, seq: int, ack: int, flags: int, payload: bytes = b"") -> bytes:
    return struct.pack("!HHIIBBHHH", sport, dport, seq, ack, 5 << 4, flags, 64240, 0, 0) + payload


def icmp_echo(kind: int, ident: int, seq: int) -> bytes:
    body = struct.pack("!BBHHH", kind, 0, 0, ident, seq) + b"rvci-ping"
    return body[:2] + struct.pack("!H", checksum(body)) + body[4:]


def eth(dst: bytes, src: bytes, ethertype: int, payload: bytes, vlan: int = 0) -> bytes:
    tag = struct.pack("!HH", ETH_VLAN, vlan) if vlan else b""
    frame = dst + src + tag + struct.pack("!H", ethertype) + payload
    return frame + b"\0" * max(0, 60 - len(frame))  # Ethernet minimum frame size


def arp(op: int, sha: bytes, spa: str, tha: bytes, tpa: str) -> bytes:
    return struct.pack("!HHBBH", 1, ETH_IPV4, 6, 4, op) + sha + ip4(spa) + tha + ip4(tpa)


def frames():
    me, gw, dns, web = "10.0.2.15", "10.0.2.2", "10.0.2.3", "93.184.216.34"
    q = b"\x12\x34\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00\x07example\x03com\x00\x00\x01\x00\x01"
    yield eth(BCAST, MAC_A, ETH_ARP, arp(1, MAC_A, me, b"\0" * 6, gw))
    yield eth(MAC_A, MAC_B, ETH_ARP, arp(2, MAC_B, gw, MAC_A, me))
    yield eth(MAC_B, MAC_A, ETH_IPV4, ipv4(me, dns, 17, udp(40000, 53, q)))
    yield eth(MAC_A, MAC_B, ETH_IPV4, ipv4(dns, me, 17, udp(53, 40000, q + ip4(web))))
    yield eth(MAC_B, MAC_A, ETH_IPV4, ipv4(me, web, 6, tcp(50000, 80, 1000, 0, 0x02)))
    yield eth(MAC_A, MAC_B, ETH_IPV4, ipv4(web, me, 6, tcp(80, 50000, 5000, 1001, 0x12)))
    yield eth(MAC_B, MAC_A, ETH_IPV4, ipv4(me, web, 6, tcp(50000, 80, 1001, 5001, 0x10)))
    get = b"GET / HTTP/1.1\r\nHost: example.com\r\nUser-Agent: rvci\r\n\r\n"
    yield eth(MAC_B, MAC_A, ETH_IPV4, ipv4(me, web, 6, tcp(50000, 80, 1001, 5001, 0x18, get)))
    yield eth(MAC_B, MAC_A, ETH_IPV4, ipv4(me, gw, 1, icmp_echo(8, 7, 1)))
    yield eth(MAC_A, MAC_B, ETH_IPV4, ipv4(gw, me, 1, icmp_echo(0, 7, 1)))
    ll = bytes.fromhex("fe800000000000000000000000000001")
    mc = bytes.fromhex("ff020000000000000000000000000001")
    yield eth(bytes.fromhex("333300000001"), MAC_A, ETH_IPV6, ipv6(ll, mc, 17, udp(5353, 5353, b"mdns")))
    yield eth(MAC_B, MAC_A, ETH_IPV4,
              ipv4("192.168.100.10", "192.168.100.1", 17, udp(12345, 161, b"snmp-get")), vlan=100)


def main() -> None:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name("sample.pcap")
    data = bytearray(struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, 1))
    t0 = 1765000000  # fixed timestamps: one packet per second
    for i, frame in enumerate(frames()):
        data += struct.pack("<IIII", t0 + i, 0, len(frame), len(frame)) + frame
    out.write_bytes(bytes(data))
    print(f"wrote {out} ({len(data)} bytes)")


if __name__ == "__main__":
    main()
