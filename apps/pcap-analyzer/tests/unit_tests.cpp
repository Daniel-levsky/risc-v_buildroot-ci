// Unit tests without external frameworks: a tiny TEST/CHECK harness.
// Packets are built byte by byte, so every test documents the wire format it covers.
#include "decoder.hpp"
#include "pcap_reader.hpp"
#include "stats.hpp"

#include <cstdint>
#include <functional>
#include <iostream>
#include <sstream>
#include <string>
#include <vector>

namespace {

struct TestCase {
    const char* name;
    std::function<void()> fn;
};
std::vector<TestCase>& registry() {
    static std::vector<TestCase> tests;
    return tests;
}
int g_failures = 0;

struct Register {
    Register(const char* name, std::function<void()> fn) { registry().push_back({name, std::move(fn)}); }
};

#define TEST(name)                                       \
    void name();                                         \
    const Register reg_##name(#name, name);              \
    void name()

#define CHECK(cond)                                                                      \
    do {                                                                                 \
        if (!(cond)) {                                                                   \
            ++g_failures;                                                                \
            std::cerr << "  FAIL " << __FILE__ << ":" << __LINE__ << ": " #cond "\n";    \
        }                                                                                \
    } while (0)

#define CHECK_EQ(a, b)                                                                   \
    do {                                                                                 \
        const auto va = (a);                                                             \
        const auto vb = (b);                                                             \
        if (!(va == vb)) {                                                               \
            ++g_failures;                                                                \
            std::cerr << "  FAIL " << __FILE__ << ":" << __LINE__ << ": " #a " == " #b   \
                      << " (" << va << " vs " << vb << ")\n";                            \
        }                                                                                \
    } while (0)

using Bytes = std::vector<uint8_t>;

void put16(Bytes& b, uint16_t v) {
    b.push_back(static_cast<uint8_t>(v >> 8));
    b.push_back(static_cast<uint8_t>(v));
}
void append(Bytes& b, const Bytes& more) { b.insert(b.end(), more.begin(), more.end()); }

Bytes ipv4(const Bytes& src, const Bytes& dst, uint8_t proto, const Bytes& payload, uint16_t frag = 0x4000) {
    Bytes b{0x45, 0};
    put16(b, static_cast<uint16_t>(20 + payload.size()));
    put16(b, 1);       // id
    put16(b, frag);    // flags + fragment offset
    b.push_back(64);   // TTL
    b.push_back(proto);
    put16(b, 0);       // checksum (not verified by the decoder)
    append(b, src);
    append(b, dst);
    append(b, payload);
    return b;
}

Bytes udp(uint16_t sport, uint16_t dport, size_t payload_len = 4) {
    Bytes b;
    put16(b, sport);
    put16(b, dport);
    put16(b, static_cast<uint16_t>(8 + payload_len));
    put16(b, 0);
    b.resize(b.size() + payload_len, 0x42);
    return b;
}

Bytes tcp(uint16_t sport, uint16_t dport) {
    Bytes b;
    put16(b, sport);
    put16(b, dport);
    b.resize(20, 0);
    b[12] = 5 << 4;  // data offset
    return b;
}

Bytes ethernet(uint16_t ethertype, const Bytes& payload, uint16_t vlan = 0) {
    Bytes b(12, 0xaa);  // dst + src MAC
    if (vlan) {
        put16(b, 0x8100);
        put16(b, vlan);
    }
    put16(b, ethertype);
    append(b, payload);
    return b;
}

const Bytes kA{10, 0, 2, 15};
const Bytes kB{10, 0, 2, 2};

// Serialises a pcap file; little = little-endian writer, nano = ns timestamps.
std::string pcap_file(uint32_t linktype, const std::vector<Bytes>& frames, bool little = true,
                      bool nano = false) {
    std::string s;
    auto u32 = [&](uint32_t v) {
        for (int i = 0; i < 4; ++i) {
            const int shift = little ? 8 * i : 8 * (3 - i);
            s.push_back(static_cast<char>((v >> shift) & 0xff));
        }
    };
    auto u16 = [&](uint16_t v) {
        for (int i = 0; i < 2; ++i) {
            const int shift = little ? 8 * i : 8 * (1 - i);
            s.push_back(static_cast<char>((v >> shift) & 0xff));
        }
    };
    u32(nano ? 0xa1b23c4d : 0xa1b2c3d4);
    u16(2);
    u16(4);
    u32(0);
    u32(0);
    u32(65535);
    u32(linktype);
    uint32_t sec = 100;
    for (const auto& f : frames) {
        u32(sec++);
        u32(nano ? 500000000 : 500000);
        u32(static_cast<uint32_t>(f.size()));
        u32(static_cast<uint32_t>(f.size()));
        s.append(f.begin(), f.end());
    }
    return s;
}

// ---------------------------------------------------------------- reader

TEST(reader_little_endian_microseconds) {
    std::istringstream in(pcap_file(pcap::kLinkEthernet, {ethernet(0x0800, ipv4(kA, kB, 17, udp(1, 2)))}));
    pcap::Reader r(in);
    CHECK(!r.swapped());
    CHECK(!r.nanosecond());
    CHECK_EQ(r.linktype(), 1u);
    pcap::Record rec;
    CHECK(r.next(rec));
    CHECK_EQ(rec.ts_ns, 100500000000ull);
    CHECK(!r.next(rec));
    CHECK(!r.truncated());
}

TEST(reader_big_endian_nanoseconds) {
    std::istringstream in(pcap_file(pcap::kLinkRawIp, {ipv4(kA, kB, 6, tcp(1, 2))}, false, true));
    pcap::Reader r(in);
    CHECK(r.swapped());
    CHECK(r.nanosecond());
    CHECK_EQ(r.linktype(), 101u);
    pcap::Record rec;
    CHECK(r.next(rec));
    CHECK_EQ(rec.ts_ns, 100500000000ull);
    CHECK_EQ(rec.data.size(), size_t{40});
}

TEST(reader_rejects_pcapng_and_garbage) {
    for (const std::string& data : {std::string("\x0a\x0d\x0d\x0a" + std::string(20, '\0')),
                                    std::string(24, 'x'), std::string("short")}) {
        std::istringstream in(data);
        bool threw = false;
        try {
            pcap::Reader r(in);
        } catch (const pcap::Error&) {
            threw = true;
        }
        CHECK(threw);
    }
}

TEST(reader_detects_truncated_record) {
    std::string file = pcap_file(pcap::kLinkEthernet, {ethernet(0x0800, ipv4(kA, kB, 17, udp(1, 2)))});
    file.resize(file.size() - 5);  // cut the last packet
    std::istringstream in(file);
    pcap::Reader r(in);
    pcap::Record rec;
    CHECK(!r.next(rec));
    CHECK(r.truncated());
}

TEST(reader_rejects_huge_record) {
    std::string file = pcap_file(pcap::kLinkEthernet, {Bytes(10, 0)});
    file[24 + 8] = '\x00';
    file[24 + 9] = '\x00';
    file[24 + 10] = '\x10';  // incl_len = 0x00100000 = 1 MiB
    std::istringstream in(file);
    pcap::Reader r(in);
    pcap::Record rec;
    bool threw = false;
    try {
        r.next(rec);
    } catch (const pcap::Error&) {
        threw = true;
    }
    CHECK(threw);
}

// ---------------------------------------------------------------- decoder

TEST(decode_ethernet_ipv4_udp) {
    const Bytes f = ethernet(0x0800, ipv4(kA, kB, 17, udp(40000, 53)));
    const auto p = pcap::decode(pcap::kLinkEthernet, f.data(), f.size());
    CHECK(p.net == pcap::Network::IPv4);
    CHECK(p.transport == pcap::Transport::Udp);
    CHECK_EQ(p.src, std::string("10.0.2.15"));
    CHECK_EQ(p.dst, std::string("10.0.2.2"));
    CHECK_EQ(p.src_port, 40000);
    CHECK_EQ(p.dst_port, 53);
    CHECK(!p.malformed);
}

TEST(decode_vlan_tag) {
    const Bytes f = ethernet(0x0800, ipv4(kA, kB, 6, tcp(1234, 443)), 100);
    const auto p = pcap::decode(pcap::kLinkEthernet, f.data(), f.size());
    CHECK_EQ(p.vlan, 100);
    CHECK(p.transport == pcap::Transport::Tcp);
    CHECK_EQ(p.dst_port, 443);
}

TEST(decode_ipv6_udp) {
    Bytes ip6{0x60, 0, 0, 0};
    put16(ip6, 12);
    ip6.push_back(17);   // next header: UDP
    ip6.push_back(64);
    Bytes src(16, 0), dst(16, 0);
    src[0] = 0xfe; src[1] = 0x80; src[15] = 1;
    dst[0] = 0xff; dst[1] = 0x02; dst[15] = 1;
    append(ip6, src);
    append(ip6, dst);
    append(ip6, udp(5353, 5353));
    const Bytes f = ethernet(0x86dd, ip6);
    const auto p = pcap::decode(pcap::kLinkEthernet, f.data(), f.size());
    CHECK(p.net == pcap::Network::IPv6);
    CHECK(p.transport == pcap::Transport::Udp);
    CHECK_EQ(p.src, std::string("fe80:0:0:0:0:0:0:1"));
    CHECK_EQ(p.dst_port, 5353);
}

TEST(decode_ipv4_fragment_has_no_ports) {
    const Bytes f = ethernet(0x0800, ipv4(kA, kB, 17, Bytes(16, 0), 0x0010));  // offset 16*8
    const auto p = pcap::decode(pcap::kLinkEthernet, f.data(), f.size());
    CHECK(p.fragment);
    CHECK(p.transport == pcap::Transport::Udp);
    CHECK_EQ(p.src_port, 0);
    CHECK(!p.malformed);
}

TEST(decode_truncated_headers_are_malformed_not_crash) {
    const Bytes full = ethernet(0x0800, ipv4(kA, kB, 6, tcp(1, 2)));
    // Every prefix of a valid frame must decode without reading out of bounds
    // (run under -fsanitize=address to prove it).
    for (size_t len = 0; len < full.size(); ++len) {
        const auto p = pcap::decode(pcap::kLinkEthernet, full.data(), len);
        CHECK(p.malformed || p.net != pcap::Network::IPv4 || len >= 34);
    }
    const auto p = pcap::decode(pcap::kLinkEthernet, full.data(), 20);
    CHECK(p.malformed);
}

TEST(decode_linux_sll) {
    Bytes f(14, 0);
    put16(f, 0x0800);
    append(f, ipv4(kA, kB, 1, Bytes(8, 0)));
    const auto p = pcap::decode(pcap::kLinkLinuxSll, f.data(), f.size());
    CHECK(p.net == pcap::Network::IPv4);
    CHECK(p.transport == pcap::Transport::Icmp);
}

// 802.11 QoS data frame with LLC/SNAP, as produced by ns-3 Wi-Fi PCAP tracing.
Bytes wifi_qos_data(const Bytes& ip_packet) {
    Bytes f{0x88, 0x00};      // frame control: type=data(2), subtype=QoS data(8)
    put16(f, 0);              // duration
    f.resize(f.size() + 18, 0x02);  // addr1..3
    put16(f, 0);              // sequence control
    put16(f, 0);              // QoS control
    append(f, {0xaa, 0xaa, 0x03, 0x00, 0x00, 0x00});
    put16(f, 0x0800);
    append(f, ip_packet);
    return f;
}

TEST(decode_80211_qos_data) {
    const Bytes f = wifi_qos_data(ipv4(Bytes{10, 1, 1, 1}, Bytes{10, 1, 1, 2}, 17, udp(49153, 9)));
    const auto p = pcap::decode(pcap::kLinkIeee80211, f.data(), f.size());
    CHECK(p.net == pcap::Network::IPv4);
    CHECK(p.transport == pcap::Transport::Udp);
    CHECK_EQ(p.dst, std::string("10.1.1.2"));
    CHECK_EQ(p.dst_port, 9);
}

TEST(decode_80211_ack_is_not_ip) {
    const Bytes ack{0xd4, 0x00, 0x00, 0x00, 1, 2, 3, 4, 5, 6, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0};
    const auto p = pcap::decode(pcap::kLinkIeee80211, ack.data(), ack.size());
    CHECK(p.net == pcap::Network::Other);
    CHECK(!p.malformed);
}

TEST(decode_radiotap_wrapped_80211) {
    Bytes f{0, 0, 8, 0, 0, 0, 0, 0};  // minimal radiotap header, length 8 (little-endian)
    append(f, wifi_qos_data(ipv4(kA, kB, 6, tcp(1, 80))));
    const auto p = pcap::decode(pcap::kLinkRadiotap, f.data(), f.size());
    CHECK(p.transport == pcap::Transport::Tcp);
    CHECK_EQ(p.dst_port, 80);
}

// ---------------------------------------------------------------- stats

TEST(stats_counts_flows_and_top_lists) {
    pcap::Stats s;
    auto add = [&](const Bytes& frame, uint64_t ts) {
        s.add(pcap::decode(pcap::kLinkEthernet, frame.data(), frame.size()), ts,
              static_cast<uint32_t>(frame.size()));
    };
    add(ethernet(0x0800, ipv4(kA, kB, 6, tcp(50000, 80))), 1'000'000'000);
    add(ethernet(0x0800, ipv4(kB, kA, 6, tcp(80, 50000))), 1'500'000'000);  // same flow, reverse
    add(ethernet(0x0800, ipv4(kA, kB, 17, udp(40000, 53))), 2'000'000'000);
    add(ethernet(0x0806, Bytes(28, 0)), 3'000'000'000);

    CHECK_EQ(s.packets(), 4u);
    CHECK_EQ(s.flows(), size_t{2});
    CHECK_EQ(s.duration_s(), 2.0);
    CHECK_EQ(s.by_network().at("ipv4").packets, 3u);
    CHECK_EQ(s.by_network().at("arp").packets, 1u);
    const auto ports = s.top_ports(5);
    CHECK_EQ(ports.size(), size_t{2});
    CHECK_EQ(ports[0].first, std::string("tcp/80"));
    CHECK_EQ(ports[0].second.packets, 2u);
    const auto src = s.top_sources(1);
    CHECK_EQ(src.size(), size_t{1});
    CHECK_EQ(src[0].first, std::string("10.0.2.15"));

    std::ostringstream json;
    s.print_json(json, 5);
    CHECK(json.str().find("\"packets\": 4, ") == 1);
    CHECK(json.str().find("\"tcp/80\"") != std::string::npos);
}

}  // namespace

int main() {
    int failed_tests = 0;
    for (const auto& t : registry()) {
        const int before = g_failures;
        t.fn();
        const bool ok = g_failures == before;
        std::cout << (ok ? "[ OK ] " : "[FAIL] ") << t.name << "\n";
        if (!ok) ++failed_tests;
    }
    std::cout << registry().size() - static_cast<size_t>(failed_tests) << "/" << registry().size()
              << " tests passed\n";
    return failed_tests == 0 ? 0 : 1;
}
