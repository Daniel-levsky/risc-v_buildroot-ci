#include "decoder.hpp"

#include "pcap_reader.hpp"

#include <cstdio>

namespace pcap {

namespace {

constexpr uint16_t kEtherIPv4 = 0x0800;
constexpr uint16_t kEtherArp = 0x0806;
constexpr uint16_t kEtherVlan = 0x8100;
constexpr uint16_t kEtherQinQ = 0x88a8;
constexpr uint16_t kEtherIPv6 = 0x86dd;

constexpr uint8_t kProtoIcmp = 1;
constexpr uint8_t kProtoTcp = 6;
constexpr uint8_t kProtoUdp = 17;
constexpr uint8_t kProtoIcmpv6 = 58;

// Network protocols use big-endian ("network byte order").
uint16_t be16(const uint8_t* p) { return static_cast<uint16_t>(p[0] << 8 | p[1]); }
// Radiotap is the exception: its fields are little-endian.
uint16_t le16(const uint8_t* p) { return static_cast<uint16_t>(p[1] << 8 | p[0]); }

std::string ipv4_str(const uint8_t* p) {
    char buf[16];
    std::snprintf(buf, sizeof buf, "%u.%u.%u.%u", p[0], p[1], p[2], p[3]);
    return buf;
}

// Full (uncompressed) form, e.g. fe80:0:0:0:0:0:0:1: simple and unambiguous.
std::string ipv6_str(const uint8_t* p) {
    char buf[40];
    std::snprintf(buf, sizeof buf, "%x:%x:%x:%x:%x:%x:%x:%x", be16(p), be16(p + 2), be16(p + 4),
                  be16(p + 6), be16(p + 8), be16(p + 10), be16(p + 12), be16(p + 14));
    return buf;
}

void decode_ports(Packet& pkt, const uint8_t* p, size_t len) {
    if (len < 4) {
        pkt.malformed = true;
        return;
    }
    pkt.src_port = be16(p);
    pkt.dst_port = be16(p + 2);
}

Transport transport_of(uint8_t proto) {
    switch (proto) {
    case kProtoTcp: return Transport::Tcp;
    case kProtoUdp: return Transport::Udp;
    case kProtoIcmp: return Transport::Icmp;
    case kProtoIcmpv6: return Transport::Icmpv6;
    default: return Transport::Other;
    }
}

void decode_transport(Packet& pkt, uint8_t proto, const uint8_t* p, size_t len) {
    pkt.transport = transport_of(proto);
    if (pkt.transport == Transport::Tcp) {
        if (len < 20) pkt.malformed = true;  // minimal TCP header
        decode_ports(pkt, p, len);
    } else if (pkt.transport == Transport::Udp) {
        if (len < 8) pkt.malformed = true;  // UDP header
        decode_ports(pkt, p, len);
    }
}

void decode_ipv4(Packet& pkt, const uint8_t* p, size_t len) {
    pkt.net = Network::IPv4;
    if (len < 20 || (p[0] >> 4) != 4) {
        pkt.malformed = true;
        return;
    }
    const size_t ihl = static_cast<size_t>(p[0] & 0x0f) * 4;  // header length in 32-bit words
    if (ihl < 20 || ihl > len) {
        pkt.malformed = true;
        return;
    }
    pkt.src = ipv4_str(p + 12);
    pkt.dst = ipv4_str(p + 16);

    // Trust the IP total length over the frame length (Ethernet pads short frames).
    size_t total = be16(p + 2);
    if (total < ihl) {
        pkt.malformed = true;
        return;
    }
    if (total > len) total = len;  // snaplen cut the packet: decode what we have

    const uint16_t frag_offset = be16(p + 6) & 0x1fff;
    if (frag_offset != 0) {
        pkt.fragment = true;  // only the first fragment carries the L4 header
        pkt.transport = transport_of(p[9]);
        return;
    }
    decode_transport(pkt, p[9], p + ihl, total - ihl);
}

void decode_ipv6(Packet& pkt, const uint8_t* p, size_t len) {
    pkt.net = Network::IPv6;
    if (len < 40 || (p[0] >> 4) != 6) {
        pkt.malformed = true;
        return;
    }
    pkt.src = ipv6_str(p + 8);
    pkt.dst = ipv6_str(p + 24);
    // Extension headers are not followed: they are rare in practice and the
    // next-header value then shows up as "other".
    decode_transport(pkt, p[6], p + 40, len - 40);
}

void decode_ethertype(Packet& pkt, uint16_t type, const uint8_t* p, size_t len) {
    switch (type) {
    case kEtherIPv4:
        decode_ipv4(pkt, p, len);
        break;
    case kEtherIPv6:
        decode_ipv6(pkt, p, len);
        break;
    case kEtherArp:
        pkt.net = Network::Arp;
        break;
    default:
        pkt.net = Network::Other;
    }
}

void decode_ethernet(Packet& pkt, const uint8_t* p, size_t len) {
    if (len < 14) {
        pkt.malformed = true;
        return;
    }
    size_t off = 12;  // skip destination and source MAC
    uint16_t type = be16(p + off);
    // Up to two VLAN tags (802.1Q, QinQ): 4 bytes each, VLAN id in the low 12 bits.
    for (int tags = 0; (type == kEtherVlan || type == kEtherQinQ) && tags < 2; ++tags) {
        if (len < off + 6) {
            pkt.malformed = true;
            return;
        }
        if (pkt.vlan == 0) pkt.vlan = be16(p + off + 2) & 0x0fff;
        off += 4;
        type = be16(p + off);
    }
    off += 2;
    decode_ethertype(pkt, type, p + off, len - off);
}

// Linux "cooked" capture (tcpdump -i any): 16-byte header, protocol at offset 14.
void decode_linux_sll(Packet& pkt, const uint8_t* p, size_t len) {
    if (len < 16) {
        pkt.malformed = true;
        return;
    }
    decode_ethertype(pkt, be16(p + 14), p + 16, len - 16);
}

void decode_raw_ip(Packet& pkt, const uint8_t* p, size_t len) {
    if (len < 1) {
        pkt.malformed = true;
        return;
    }
    switch (p[0] >> 4) {
    case 4: decode_ipv4(pkt, p, len); break;
    case 6: decode_ipv6(pkt, p, len); break;
    default: pkt.malformed = true;
    }
}

// IEEE 802.11 (Wi-Fi) frame, as written by ns-3 or by a monitor-mode capture.
// Only data frames carry IP; their payload starts with an LLC/SNAP header
// (AA AA 03 00 00 00 + EtherType).
void decode_80211(Packet& pkt, const uint8_t* p, size_t len) {
    if (len < 24) {
        pkt.malformed = true;
        return;
    }
    const uint8_t fc0 = p[0];
    const uint8_t fc1 = p[1];
    const uint8_t type = (fc0 >> 2) & 0x3;
    const uint8_t subtype = (fc0 >> 4) & 0xf;
    if (type != 2) {               // 0 = management, 1 = control
        pkt.net = Network::Other;  // beacons, ACKs, RTS/CTS...
        return;
    }
    if (subtype & 0x4) {           // "null" data frames carry no payload
        pkt.net = Network::None;
        return;
    }
    size_t off = 24;
    const bool to_ds = fc1 & 0x1;
    const bool from_ds = fc1 & 0x2;
    if (to_ds && from_ds) off += 6;  // 4-address frame (mesh / WDS)
    if (subtype & 0x8) off += 2;     // QoS data: QoS control field
    if (fc1 & 0x40) {                // protected (encrypted) payload
        pkt.net = Network::Other;
        return;
    }
    if (len < off + 8 || p[off] != 0xaa || p[off + 1] != 0xaa || p[off + 2] != 0x03) {
        pkt.malformed = true;
        return;
    }
    const uint16_t ethertype = be16(p + off + 6);
    off += 8;
    decode_ethertype(pkt, ethertype, p + off, len - off);
}

void decode_radiotap(Packet& pkt, const uint8_t* p, size_t len) {
    if (len < 4) {
        pkt.malformed = true;
        return;
    }
    const size_t hdr_len = le16(p + 2);
    if (hdr_len < 8 || hdr_len > len) {
        pkt.malformed = true;
        return;
    }
    decode_80211(pkt, p + hdr_len, len - hdr_len);
}

}  // namespace

Packet decode(uint32_t linktype, const uint8_t* data, size_t len) {
    Packet pkt;
    switch (linktype) {
    case kLinkEthernet: decode_ethernet(pkt, data, len); break;
    case kLinkRawIp: decode_raw_ip(pkt, data, len); break;
    case kLinkLinuxSll: decode_linux_sll(pkt, data, len); break;
    case kLinkIeee80211: decode_80211(pkt, data, len); break;
    case kLinkRadiotap: decode_radiotap(pkt, data, len); break;
    default: pkt.net = Network::Other;
    }
    return pkt;
}

const char* to_string(Network n) {
    switch (n) {
    case Network::None: return "none";
    case Network::IPv4: return "ipv4";
    case Network::IPv6: return "ipv6";
    case Network::Arp: return "arp";
    case Network::Other: return "other";
    }
    return "?";
}

const char* to_string(Transport t) {
    switch (t) {
    case Transport::None: return "none";
    case Transport::Tcp: return "tcp";
    case Transport::Udp: return "udp";
    case Transport::Icmp: return "icmp";
    case Transport::Icmpv6: return "icmpv6";
    case Transport::Other: return "other";
    }
    return "?";
}

}  // namespace pcap
