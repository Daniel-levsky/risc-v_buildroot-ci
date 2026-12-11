// Reader for the classic libpcap file format (not pcapng), no external libraries.
//
// File layout:
//   global header (24 bytes): magic, version, thiszone, sigfigs, snaplen, linktype
//   then records:  record header (16 bytes): ts_sec, ts_frac, incl_len, orig_len
//                  followed by incl_len bytes of packet data
// The magic number tells the byte order of the writer and whether the
// fractional timestamp is in microseconds or nanoseconds.
#pragma once

#include <cstdint>
#include <istream>
#include <stdexcept>
#include <string>
#include <vector>

namespace pcap {

class Error : public std::runtime_error {
public:
    using std::runtime_error::runtime_error;
};

// Link-layer header types (https://www.tcpdump.org/linktypes.html).
enum LinkType : uint32_t {
    kLinkEthernet = 1,
    kLinkRawIp = 101,
    kLinkIeee80211 = 105,
    kLinkLinuxSll = 113,
    kLinkRadiotap = 127,
};

struct Record {
    uint64_t ts_ns = 0;          // timestamp, nanoseconds since the epoch
    uint32_t orig_len = 0;       // length of the packet on the wire
    std::vector<uint8_t> data;   // captured bytes (may be shorter than orig_len)
};

class Reader {
public:
    // Reads and validates the global header. Throws pcap::Error.
    explicit Reader(std::istream& in);

    // Reads the next record. Returns false at a clean end of file.
    // A record cut off in the middle sets truncated() and also returns false.
    bool next(Record& rec);

    uint32_t linktype() const { return linktype_; }
    uint32_t snaplen() const { return snaplen_; }
    bool nanosecond() const { return nanosecond_; }
    bool swapped() const { return swapped_; }
    bool truncated() const { return truncated_; }

    // Upper bound for a single record; larger values mean a corrupt file.
    static constexpr uint32_t kMaxRecordLen = 256 * 1024;

private:
    uint32_t u32(const uint8_t* p) const;

    std::istream& in_;
    bool swapped_ = false;
    bool nanosecond_ = false;
    bool truncated_ = false;
    uint32_t snaplen_ = 0;
    uint32_t linktype_ = 0;
};

}  // namespace pcap
