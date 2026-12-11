#include "stats.hpp"

#include <algorithm>
#include <iomanip>

namespace pcap {

namespace {

void bump(Counter& c, uint32_t len) {
    ++c.packets;
    c.bytes += len;
}

std::vector<std::pair<std::string, Counter>> top(const std::map<std::string, Counter>& m, size_t n) {
    std::vector<std::pair<std::string, Counter>> v(m.begin(), m.end());
    std::sort(v.begin(), v.end(), [](const auto& a, const auto& b) {
        if (a.second.packets != b.second.packets) return a.second.packets > b.second.packets;
        return a.first < b.first;
    });
    if (v.size() > n) v.resize(n);
    return v;
}

// Keys are IP addresses, protocol names and port numbers: no characters that
// need JSON escaping, but escape quotes and backslashes anyway to be safe.
std::string json_str(const std::string& s) {
    std::string out = "\"";
    for (char c : s) {
        if (c == '"' || c == '\\') out += '\\';
        out += c;
    }
    return out + "\"";
}

void json_counter_map(std::ostream& out, const std::map<std::string, Counter>& m) {
    out << "{";
    bool first = true;
    for (const auto& [key, c] : m) {
        out << (first ? "" : ", ") << json_str(key) << ": {\"packets\": " << c.packets
            << ", \"bytes\": " << c.bytes << "}";
        first = false;
    }
    out << "}";
}

void json_top(std::ostream& out, const char* key_name,
              const std::vector<std::pair<std::string, Counter>>& v) {
    out << "[";
    for (size_t i = 0; i < v.size(); ++i) {
        out << (i ? ", " : "") << "{\"" << key_name << "\": " << json_str(v[i].first)
            << ", \"packets\": " << v[i].second.packets << ", \"bytes\": " << v[i].second.bytes << "}";
    }
    out << "]";
}

void text_top(std::ostream& out, const char* title,
              const std::vector<std::pair<std::string, Counter>>& v) {
    if (v.empty()) return;
    out << "\n" << title << ":\n";
    for (const auto& [key, c] : v) {
        out << "  " << std::left << std::setw(40) << key << std::right << std::setw(10) << c.packets
            << " pkts " << std::setw(12) << c.bytes << " bytes\n";
    }
}

}  // namespace

void Stats::add(const Packet& pkt, uint64_t ts_ns, uint32_t wire_len) {
    if (total_.packets == 0 || ts_ns < first_ts_) first_ts_ = ts_ns;
    if (ts_ns > last_ts_) last_ts_ = ts_ns;
    bump(total_, wire_len);

    if (pkt.malformed) ++malformed_;
    if (pkt.fragment) ++fragments_;
    if (pkt.vlan != 0) ++vlan_tagged_;

    bump(by_network_[to_string(pkt.net)], wire_len);
    if (pkt.transport != Transport::None) bump(by_transport_[to_string(pkt.transport)], wire_len);
    if (!pkt.src.empty()) bump(by_src_[pkt.src], wire_len);
    if (!pkt.dst.empty()) bump(by_dst_[pkt.dst], wire_len);

    const bool has_ports = (pkt.transport == Transport::Tcp || pkt.transport == Transport::Udp) &&
                           !pkt.malformed && !pkt.fragment;
    if (has_ports) {
        const uint16_t service = std::min(pkt.src_port, pkt.dst_port);
        bump(by_port_[std::string(to_string(pkt.transport)) + "/" + std::to_string(service)], wire_len);
    }

    if (!pkt.src.empty()) {
        auto a = std::make_pair(pkt.src, pkt.src_port);
        auto b = std::make_pair(pkt.dst, pkt.dst_port);
        if (b < a) std::swap(a, b);
        flows_.emplace(a.first, a.second, b.first, b.second, static_cast<int>(pkt.transport));
    }
}

double Stats::duration_s() const {
    return total_.packets ? static_cast<double>(last_ts_ - first_ts_) / 1e9 : 0.0;
}

std::vector<std::pair<std::string, Counter>> Stats::top_sources(size_t n) const { return top(by_src_, n); }
std::vector<std::pair<std::string, Counter>> Stats::top_destinations(size_t n) const { return top(by_dst_, n); }
std::vector<std::pair<std::string, Counter>> Stats::top_ports(size_t n) const { return top(by_port_, n); }

void Stats::print_text(std::ostream& out, size_t top_n) const {
    const double dur = duration_s();
    out << "Packets:    " << total_.packets << "\n"
        << "Bytes:      " << total_.bytes << "\n"
        << "Duration:   " << std::fixed << std::setprecision(3) << dur << " s\n";
    if (dur > 0) {
        out << "Avg rate:   " << std::setprecision(1) << static_cast<double>(total_.packets) / dur << " pkt/s, "
            << static_cast<double>(total_.bytes) * 8.0 / dur / 1000.0 << " kbit/s\n";
    }
    out << "Flows:      " << flows_.size() << "\n"
        << "Malformed:  " << malformed_ << "\n";
    if (fragments_) out << "Fragments:  " << fragments_ << "\n";
    if (vlan_tagged_) out << "VLAN-tagged: " << vlan_tagged_ << "\n";

    out << "\nNetwork layer:\n";
    for (const auto& [name, c] : by_network_) {
        out << "  " << std::left << std::setw(10) << name << std::right << std::setw(10) << c.packets << " pkts\n";
    }
    if (!by_transport_.empty()) {
        out << "\nTransport layer:\n";
        for (const auto& [name, c] : by_transport_) {
            out << "  " << std::left << std::setw(10) << name << std::right << std::setw(10) << c.packets << " pkts\n";
        }
    }
    text_top(out, "Top sources", top_sources(top_n));
    text_top(out, "Top destinations", top_destinations(top_n));
    text_top(out, "Top services (lower port)", top_ports(top_n));
}

void Stats::print_json(std::ostream& out, size_t top_n) const {
    out << "{\"packets\": " << total_.packets << ", \"bytes\": " << total_.bytes
        << ", \"duration_s\": " << std::fixed << std::setprecision(6) << duration_s()
        << ", \"flows\": " << flows_.size() << ", \"malformed\": " << malformed_
        << ", \"fragments\": " << fragments_ << ", \"vlan_tagged\": " << vlan_tagged_
        << ", \"network\": ";
    json_counter_map(out, by_network_);
    out << ", \"transport\": ";
    json_counter_map(out, by_transport_);
    out << ", \"top_sources\": ";
    json_top(out, "address", top_sources(top_n));
    out << ", \"top_destinations\": ";
    json_top(out, "address", top_destinations(top_n));
    out << ", \"top_ports\": ";
    json_top(out, "service", top_ports(top_n));
    out << "}\n";
}

}  // namespace pcap
