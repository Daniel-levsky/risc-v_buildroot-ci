// pcap-analyzer: traffic statistics for classic .pcap files.
//
//   pcap-analyzer [--json] [--top N] FILE.pcap     ("-" reads standard input)
//
// Exit codes: 0 success, 1 usage error, 2 unreadable or invalid file,
//             3 file read but truncated at the end (statistics still printed).
#include "decoder.hpp"
#include "pcap_reader.hpp"
#include "stats.hpp"

#include <cerrno>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iostream>
#include <string>

namespace {

void usage(std::ostream& out) {
    out << "usage: pcap-analyzer [--json] [--top N] FILE.pcap\n"
           "  --json    machine-readable output\n"
           "  --top N   length of top-N lists (default 5)\n"
           "  FILE      classic pcap file, '-' for standard input\n";
}

}  // namespace

int main(int argc, char** argv) {
    bool json = false;
    size_t top_n = 5;
    std::string path;

    for (int i = 1; i < argc; ++i) {
        const std::string arg = argv[i];
        if (arg == "--json") {
            json = true;
        } else if (arg == "--top" && i + 1 < argc) {
            char* end = nullptr;
            const long n = std::strtol(argv[++i], &end, 10);
            if (*end != '\0' || n < 1 || n > 1000) {
                std::cerr << "pcap-analyzer: --top expects a number 1..1000\n";
                return 1;
            }
            top_n = static_cast<size_t>(n);
        } else if (arg == "-h" || arg == "--help") {
            usage(std::cout);
            return 0;
        } else if (path.empty() && (arg == "-" || arg[0] != '-')) {
            path = arg;
        } else {
            usage(std::cerr);
            return 1;
        }
    }
    if (path.empty()) {
        usage(std::cerr);
        return 1;
    }

    std::ifstream file;
    if (path != "-") {
        file.open(path, std::ios::binary);
        if (!file) {
            std::cerr << "pcap-analyzer: cannot open " << path << ": " << std::strerror(errno) << "\n";
            return 2;
        }
    }
    std::istream& in = (path == "-") ? std::cin : file;

    try {
        pcap::Reader reader(in);
        pcap::Stats stats;
        pcap::Record rec;
        while (reader.next(rec)) {
            const auto pkt = pcap::decode(reader.linktype(), rec.data.data(), rec.data.size());
            stats.add(pkt, rec.ts_ns, rec.orig_len);
        }

        if (json) {
            stats.print_json(std::cout, top_n);
        } else {
            std::cout << "File:       " << path << " (linktype " << reader.linktype() << ")\n";
            stats.print_text(std::cout, top_n);
        }
        if (reader.truncated()) {
            std::cerr << "pcap-analyzer: warning: file is truncated, last record ignored\n";
            return 3;
        }
    } catch (const pcap::Error& e) {
        std::cerr << "pcap-analyzer: " << path << ": " << e.what() << "\n";
        return 2;
    }
    return 0;
}
