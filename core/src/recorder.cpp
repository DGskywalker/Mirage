#include "mirage/recorder.hpp"

#include <cstring>

namespace mirage {

namespace {
std::string to_hex(const std::uint8_t* out, std::size_t n) {
  static const char* d = "0123456789abcdef";
  std::string s(n * 2, '0');
  for (std::size_t i = 0; i < n; ++i) {
    s[2 * i] = d[out[i] >> 4];
    s[2 * i + 1] = d[out[i] & 15];
  }
  return s;
}
Record zero() {
  Record r;
  std::memset(&r, 0, sizeof r);
  return r;
}
}  // namespace

std::string Hasher::hex() {
  flush();
  blake3_hasher copy = h_;  // finalising does not consume the hasher, but be explicit
  std::uint8_t out[BLAKE3_OUT_LEN];
  blake3_hasher_finalize(&copy, out, BLAKE3_OUT_LEN);
  return to_hex(out, BLAKE3_OUT_LEN);
}

std::string blake3_hex(const void* data, std::size_t len) {
  blake3_hasher h;
  blake3_hasher_init(&h);
  blake3_hasher_update(&h, data, len);
  std::uint8_t out[BLAKE3_OUT_LEN];
  blake3_hasher_finalize(&h, out, BLAKE3_OUT_LEN);
  return to_hex(out, BLAKE3_OUT_LEN);
}

Recorder::Recorder(Bus& bus) {
  bus.trades.subscribe<Recorder, &Recorder::on_trade>(this);
  bus.orders.subscribe<Recorder, &Recorder::on_order>(this);
  bus.own_fills.subscribe<Recorder, &Recorder::on_own_fill>(this);
  bus.hist.subscribe<Recorder, &Recorder::on_hist>(this);
  bus.agent_orders.subscribe<Recorder, &Recorder::on_agent_order>(this);
}

void Recorder::on_trade(const TradeMsg& m) {
  Record r = zero();
  r.kind = 1;
  r.a = static_cast<std::uint8_t>(m.fill.taker_side);
  r.b = static_cast<std::uint8_t>(m.fill.taker_cls);
  r.c = static_cast<std::uint8_t>(m.fill.maker_cls);
  r.ts = m.fill.ts;
  r.x = m.fill.px;
  r.y = m.fill.qty;
  r.z = static_cast<std::int64_t>(m.fill.taker_owner);
  r.w = static_cast<std::int64_t>(m.fill.maker_owner);
  full_.push(r);
  // public prints initiated by anyone other than the historical tape
  if (m.fill.taker_cls != OwnerClass::Hist) market_.push(r);
}

void Recorder::on_order(const OrderMsg& m) {
  Record r = zero();
  r.kind = 2;
  r.a = static_cast<std::uint8_t>(m.ev);
  r.b = static_cast<std::uint8_t>(m.reason);
  r.c = static_cast<std::uint8_t>(m.side);
  r.d = static_cast<std::uint32_t>(m.type);
  r.ts = m.ts;
  r.x = static_cast<std::int64_t>(m.id);
  r.y = m.px;
  r.z = m.qty;
  full_.push(r);
}

void Recorder::on_own_fill(const OwnFillMsg& m) {
  Record r = zero();
  r.kind = 3;
  r.a = static_cast<std::uint8_t>(m.fill.taker_side);
  r.b = m.maker ? 1 : 0;
  r.c = m.invisible ? 1 : 0;
  r.ts = m.fill.ts;
  r.x = m.fill.px;
  r.y = m.fill.qty;
  r.z = static_cast<std::int64_t>(m.maker ? m.fill.maker_id : m.fill.taker_id);
  r.w = static_cast<std::int64_t>(m.fee * 1e8);
  full_.push(r);
}

void Recorder::on_hist(const HistMsg& m) {
  Record r = zero();
  r.kind = 4;
  r.a = static_cast<std::uint8_t>(m.kind);
  r.b = static_cast<std::uint8_t>(m.side);
  r.ts = m.ts;
  r.x = m.px;
  r.y = m.qty;
  r.z = m.after.bid;
  r.w = m.after.ask;
  full_.push(r);
  market_.push(r);
  Record q = zero();
  q.kind = 5;
  q.ts = m.ts;
  q.x = m.after.bid_qty;
  q.y = m.after.ask_qty;
  full_.push(q);
  market_.push(q);
}

void Recorder::on_agent_order(const AgentOrderMsg& m) {
  Record r = zero();
  r.kind = 6;
  r.a = static_cast<std::uint8_t>(m.side);
  r.b = static_cast<std::uint8_t>(m.type);
  r.c = m.cancel ? 1 : 0;
  r.d = m.owner;
  r.ts = m.ts;
  r.x = static_cast<std::int64_t>(m.id);
  r.y = m.px;
  r.z = m.qty;
  full_.push(r);
  market_.push(r);
}

}  // namespace mirage
