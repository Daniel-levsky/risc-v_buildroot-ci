#include "pcap_reader.hpp"

#include <array>

namespace pcap {

namespace {

constexpr uint32_t kMagicMicro = 0xa1b2c3d4;
constexpr uint32_t kMagicNano = 0xa1b23c4d;
constexpr uint32_t kMagicPcapng = 0x0a0d0d0a;

uint32_t bswap32(uint32_t v) {
    return (v >> 24) | ((v >> 8) & 0x0000ff00u) | ((v << 8) & 0x00ff0000u) | (v << 24);
}

// Reads exactly n bytes; returns how many were actually read.
std::streamsize read_exact(std::istream& in, uint8_t* dst, std::streamsize n) {
    in.read(reinterpret_cast<char*>(dst), n);
    return in.gcount();
}

}  // namespace

Reader::Reader(std::istream& in) : in_(in) {
    std::array<uint8_t, 24> hdr{};
    if (read_exact(in_, hdr.data(), hdr.size()) != static_cast<std::streamsize>(hdr.size())) {
        throw Error("file is too short for a pcap header");
    }

    // Interpret the magic in little-endian order first (the order of x86 and
    // RISC-V), then decide whether the writer used the opposite order.
    const uint32_t magic = static_cast<uint32_t>(hdr[0]) | static_cast<uint32_t>(hdr[1]) << 8 |
                           static_cast<uint32_t>(hdr[2]) << 16 | static_cast<uint32_t>(hdr[3]) << 24;
    if (magic == kMagicMicro || magic == kMagicNano) {
        swapped_ = false;
        nanosecond_ = (magic == kMagicNano);
    } else if (bswap32(magic) == kMagicMicro || bswap32(magic) == kMagicNano) {
        swapped_ = true;
        nanosecond_ = (bswap32(magic) == kMagicNano);
    } else if (magic == kMagicPcapng) {
        throw Error("pcapng format is not supported, convert with: editcap -F pcap in.pcapng out.pcap");
    } else {
        throw Error("not a pcap file (unknown magic number)");
    }

    snaplen_ = u32(&hdr[16]);
    linktype_ = u32(&hdr[20]) & 0x0fffffffu;  // upper bits may carry FCS info
}

uint32_t Reader::u32(const uint8_t* p) const {
    const uint32_t le = static_cast<uint32_t>(p[0]) | static_cast<uint32_t>(p[1]) << 8 |
                        static_cast<uint32_t>(p[2]) << 16 | static_cast<uint32_t>(p[3]) << 24;
    return swapped_ ? bswap32(le) : le;
}

bool Reader::next(Record& rec) {
    std::array<uint8_t, 16> hdr{};
    const auto got = read_exact(in_, hdr.data(), hdr.size());
    if (got == 0) {
        return false;  // clean end of file
    }
    if (got != static_cast<std::streamsize>(hdr.size())) {
        truncated_ = true;
        return false;
    }

    const uint32_t ts_sec = u32(&hdr[0]);
    const uint32_t ts_frac = u32(&hdr[4]);
    const uint32_t incl_len = u32(&hdr[8]);
    rec.orig_len = u32(&hdr[12]);

    if (incl_len > kMaxRecordLen) {
        throw Error("corrupt record: captured length " + std::to_string(incl_len) + " is too large");
    }

    rec.ts_ns = static_cast<uint64_t>(ts_sec) * 1000000000ull +
                (nanosecond_ ? ts_frac : static_cast<uint64_t>(ts_frac) * 1000ull);

    rec.data.resize(incl_len);
    if (incl_len > 0 &&
        read_exact(in_, rec.data.data(), incl_len) != static_cast<std::streamsize>(incl_len)) {
        truncated_ = true;
        return false;
    }
    return true;
}

}  // namespace pcap
