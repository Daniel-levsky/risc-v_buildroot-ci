// Protocol decoder: link layer -> network layer -> transport layer.
// Every read is bounds-checked: a short or corrupt packet is marked malformed,
// never read past the end of the buffer.
#pragma once

#include <cstddef>
#include <cstdint>
#include <string>

namespace pcap {

enum class Network { None, IPv4, IPv6, Arp, Other };
enum class Transport { None, Tcp, Udp, Icmp, Icmpv6, Other };

struct Packet {
    Network net = Network::None;
    Transport transport = Transport::None;
    std::string src;          // network-layer source address (empty if none)
    std::string dst;
    uint16_t src_port = 0;    // TCP/UDP only
    uint16_t dst_port = 0;
    uint16_t vlan = 0;        // 802.1Q VLAN id, 0 if untagged
    bool fragment = false;    // IPv4 non-first fragment: no transport header
    bool malformed = false;   // headers cut off or inconsistent
};

// Decodes one captured frame of the given pcap link type.
Packet decode(uint32_t linktype, const uint8_t* data, size_t len);

const char* to_string(Network n);
const char* to_string(Transport t);

}  // namespace pcap
