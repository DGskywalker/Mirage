#pragma once
// Pre-trade risk engine for the strategy's orders. Every rejection carries a reason code.
#include <array>
#include <cstdint>
#include <cstdlib>
#include <vector>

#include "mirage/models.hpp"

namespace mirage {

class RiskEngine {
 public:
  explicit RiskEngine(const RiskConfig& c) : c_(c), killed_(c.kill_switch) {
    const int cap = c.max_msgs < 65536 ? c.max_msgs : 65536;
    ring_.assign(static_cast<std::size_t>(cap > 0 ? cap : 1), 0);
  }

  // mid2 = bid + ask in ticks (half-tick resolution); position and open quantities in lots.
  Reject check(Side side, OrdType type, Px px, Qty qty, std::int64_t mid2, double tick_size, double lot_size,
               Qty position, Qty open_buy, Qty open_sell, Ts now) {
    Reject r = Reject::None;
    const double mid = static_cast<double>(mid2) * 0.5;
    const double ref_px = (type == OrdType::Market || px <= 0) ? mid : static_cast<double>(px);
    if (killed_) {
      r = Reject::RiskKillSwitch;
    } else if (qty > c_.max_order_qty) {
      r = Reject::RiskMaxQty;
    } else if (ref_px * tick_size * static_cast<double>(qty) * lot_size > c_.max_notional) {
      r = Reject::RiskMaxNotional;
    } else {
      const Qty worst = side == Side::Buy ? position + open_buy + qty : position - open_sell - qty;
      if (std::llabs(worst) > c_.max_position) r = Reject::RiskPosition;
    }
    if (r == Reject::None && type != OrdType::Market && mid > 0.0) {
      const double dev_bps = std::abs(static_cast<double>(px) - mid) / mid * 1e4;
      if (dev_bps > c_.price_band_bps) r = Reject::RiskPriceBand;
    }
    if (r == Reject::None && !allow_msg(now)) r = Reject::RiskThrottle;
    if (r != Reject::None) ++rejects_[static_cast<std::size_t>(r)];
    return r;
  }
  // cancels also count against the message rate (never rejected; throttle only gates new orders)
  void note_cancel(Ts now) { push(now); }
  void kill() { killed_ = true; }
  void reset_kill() { killed_ = false; }
  bool killed() const { return killed_; }
  std::uint64_t rejects(Reject r) const { return rejects_[static_cast<std::size_t>(r)]; }
  std::uint64_t total_rejects() const {
    std::uint64_t t = 0;
    for (auto x : rejects_) t += x;
    return t;
  }

 private:
  bool allow_msg(Ts now) {
    const Ts window = static_cast<Ts>(c_.msg_window_s * 1e9);
    const std::size_t cap = ring_.size();
    if (count_ >= cap) {
      // oldest of the last `cap` messages
      const Ts oldest = ring_[head_];
      if (now - oldest < window) return false;
    }
    push(now);
    return true;
  }
  void push(Ts now) {
    ring_[head_] = now;
    head_ = (head_ + 1) % ring_.size();
    if (count_ < ring_.size()) ++count_;
  }
  RiskConfig c_;
  bool killed_;
  std::vector<Ts> ring_;
  std::size_t head_ = 0;
  std::size_t count_ = 0;
  std::array<std::uint64_t, 32> rejects_{};
};

}  // namespace mirage
