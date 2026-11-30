#pragma once
// Analytics recorder: serialises every bus message into fixed 48-byte little-endian records
// streamed into two BLAKE3 hashers (full log and public market log). See note 04.
#include <array>
#include <cstdint>
#include <string>

#include "blake3.h"
#include "mirage/bus.hpp"

namespace mirage {

struct Record {
  std::uint8_t kind;
  std::uint8_t a;
  std::uint8_t b;
  std::uint8_t c;
  std::uint32_t d;
  std::int64_t ts;
  std::int64_t x;
  std::int64_t y;
  std::int64_t z;
  std::int64_t w;
};
static_assert(sizeof(Record) == 48);

class Hasher {
 public:
  Hasher() { blake3_hasher_init(&h_); }
  void push(const Record& r) {
    buf_[n_++] = r;
    ++count_;
    if (n_ == buf_.size()) flush();
  }
  void push_bytes(const void* p, std::size_t len) {
    flush();
    blake3_hasher_update(&h_, p, len);
  }
  std::string hex();
  std::uint64_t count() const { return count_; }

 private:
  void flush() {
    if (n_) blake3_hasher_update(&h_, buf_.data(), n_ * sizeof(Record));
    n_ = 0;
  }
  blake3_hasher h_;
  std::array<Record, 128> buf_{};
  std::size_t n_ = 0;
  std::uint64_t count_ = 0;
};

std::string blake3_hex(const void* data, std::size_t len);

class Recorder {
 public:
  explicit Recorder(Bus& bus);
  std::string full_hash() { return full_.hex(); }
  std::string market_hash() { return market_.hex(); }
  std::uint64_t full_records() const { return full_.count(); }
  std::uint64_t market_records() const { return market_.count(); }

  void on_trade(const TradeMsg& m);
  void on_order(const OrderMsg& m);
  void on_own_fill(const OwnFillMsg& m);
  void on_hist(const HistMsg& m);
  void on_agent_order(const AgentOrderMsg& m);

 private:
  Hasher full_;
  Hasher market_;
};

}  // namespace mirage
