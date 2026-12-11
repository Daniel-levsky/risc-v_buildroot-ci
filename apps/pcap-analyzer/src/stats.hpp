// Traffic statistics accumulated packet by packet, plus text/JSON reports.
#pragma once

#include "decoder.hpp"

#include <cstdint>
#include <map>
#include <ostream>
#include <set>
#include <string>
#include <tuple>
#include <utility>
#include <vector>

namespace pcap {

struct Counter {
    uint64_t packets = 0;
    uint64_t bytes = 0;
};

class Stats {
public:
    // wire_len: original packet length (bytes on the wire, not the captured part).
    void add(const Packet& pkt, uint64_t ts_ns, uint32_t wire_len);

    uint64_t packets() const { return total_.packets; }
    uint64_t bytes() const { return total_.bytes; }
    uint64_t malformed() const { return malformed_; }
    uint64_t fragments() const { return fragments_; }
    uint64_t vlan_tagged() const { return vlan_tagged_; }
    size_t flows() const { return flows_.size(); }
    double duration_s() const;

    const std::map<std::string, Counter>& by_network() const { return by_network_; }
    const std::map<std::string, Counter>& by_transport() const { return by_transport_; }

    // Top-N lists, largest first; ties broken by key so output is deterministic.
    std::vector<std::pair<std::string, Counter>> top_sources(size_t n) const;
    std::vector<std::pair<std::string, Counter>> top_destinations(size_t n) const;
    // Ports are counted on the server side: the lower of the two port numbers.
    std::vector<std::pair<std::string, Counter>> top_ports(size_t n) const;

    void print_text(std::ostream& out, size_t top_n) const;
    void print_json(std::ostream& out, size_t top_n) const;

private:
    // A flow is identified by its 5-tuple in canonical (sorted) order, so both
    // directions of one TCP connection count as one flow.
    using FlowKey = std::tuple<std::string, uint16_t, std::string, uint16_t, int>;

    Counter total_;
    uint64_t malformed_ = 0;
    uint64_t fragments_ = 0;
    uint64_t vlan_tagged_ = 0;
    uint64_t first_ts_ = 0;
    uint64_t last_ts_ = 0;
    std::map<std::string, Counter> by_network_;
    std::map<std::string, Counter> by_transport_;
    std::map<std::string, Counter> by_src_;
    std::map<std::string, Counter> by_dst_;
    std::map<std::string, Counter> by_port_;
    std::set<FlowKey> flows_;
};

}  // namespace pcap
