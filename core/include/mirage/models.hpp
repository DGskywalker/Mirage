#pragma once
// Pluggable behavioural models: latency, fees, propagator impact, depletion ledger and
// the queue cancel-allocation model. All randomness comes from caller-provided streams.
#include <cmath>
#include <cstdint>
#include <vector>

#include "mirage/rng.hpp"
#include "mirage/types.hpp"

namespace mirage {

// ---------------------------------------------------------------- latency
struct LatencyConfig {
  int model = 1;              // 0 = static, 1 = lognormal jitter
  double submit_us = 2000.0;  // median order-entry latency
  double cancel_us = 2000.0;  // median cancel latency
  double md_us = 1000.0;      // market-data latency (strategy sees the book this stale)
  double sigma = 0.35;        // lognormal sigma of the jitter
};

class LatencyModel {
 public:
  LatencyModel(const LatencyConfig& c, Pcg64 rng) : c_(c), rng_(rng) {}
  Ts submit() { return draw(c_.submit_us); }
  Ts cancel() { return draw(c_.cancel_us); }
  Ts md() const { return static_cast<Ts>(c_.md_us * 1000.0); }

 private:
  Ts draw(double median_us) {
    if (c_.model == 0 || c_.sigma <= 0.0) return static_cast<Ts>(median_us * 1000.0);
    return static_cast<Ts>(median_us * 1000.0 * std::exp(c_.sigma * rng_.normal()));
  }
  LatencyConfig c_;
  Pcg64 rng_;
};

// ---------------------------------------------------------------- fees
struct FeeTier {
  double min_volume = 0.0;  // 30d quote volume threshold
  double maker_bps = 2.0;
  double taker_bps = 5.0;
};
struct FeeConfig {
  std::vector<FeeTier> tiers{FeeTier{0.0, 2.0, 5.0}};
  double volume_30d = 0.0;  // selects the tier
};
class FeeModel {
 public:
  explicit FeeModel(const FeeConfig& c) {
    tier_ = c.tiers.empty() ? FeeTier{} : c.tiers.front();
    for (const auto& t : c.tiers)
      if (c.volume_30d >= t.min_volume) tier_ = t;
  }
  double fee(double notional, bool maker) const {
    return notional * (maker ? tier_.maker_bps : tier_.taker_bps) * 1e-4;
  }
  const FeeTier& tier() const { return tier_; }

 private:
  FeeTier tier_;
};

// ---------------------------------------------------------------- propagator impact
struct ImpactConfig {
  bool enabled = true;
  double g0_ticks = 0.5;      // G(0) in ticks per unit of (v/vbar)^delta
  double tau0_s = 1.0;        // kernel time scale
  double beta = 0.3;          // power-law decay exponent
  double delta = 0.5;         // volume exponent
  double vbar_lots = 180.0;   // mean historical trade size (lots)
  double tick_ms = 100.0;     // re-evaluation period
  double horizon_s = 1800.0;  // fills older than this are dropped from the sum
};

class PropagatorImpact {
 public:
  explicit PropagatorImpact(const ImpactConfig& c) : c_(c) { fills_.reserve(4096); }
  void record(Ts ts, int sign, Qty qty) {
    if (!c_.enabled || qty <= 0) return;
    fills_.push_back({ts, sign * std::pow(static_cast<double>(qty) / c_.vbar_lots, c_.delta)});
  }
  // impact in ticks at time t
  double at(Ts t) {
    double s = 0.0;
    std::size_t keep_from = 0;
    const double hz = c_.horizon_s * 1e9;
    for (std::size_t i = 0; i < fills_.size(); ++i) {
      const double dt = static_cast<double>(t - fills_[i].ts);
      if (dt > hz) {
        keep_from = i + 1;
        continue;
      }
      s += fills_[i].w * kernel(dt * 1e-9);
    }
    if (keep_from > 0 && keep_from * 2 > fills_.size()) {
      fills_.erase(fills_.begin(), fills_.begin() + static_cast<std::ptrdiff_t>(keep_from));
    }
    return s;
  }
  double kernel(double tau_s) const { return c_.g0_ticks * std::pow(1.0 + tau_s / c_.tau0_s, -c_.beta); }
  bool active() const { return !fills_.empty(); }
  const ImpactConfig& config() const { return c_; }

 private:
  struct F {
    Ts ts;
    double w;
  };
  ImpactConfig c_;
  std::vector<F> fills_;
};

// ---------------------------------------------------------------- depletion ledger
// Liquidity our aggressive orders removed, decaying with the book's resilience time.
class DepletionLedger {
 public:
  explicit DepletionLedger(double resilience_s) : tau_ns_(resilience_s * 1e9) { e_.reserve(256); }
  void add(Side s, Px px, double qty, Ts t) {
    for (auto& x : e_) {
      if (x.side == s && x.px == px) {
        x.q = value(x, t) + qty;
        x.t = t;
        return;
      }
    }
    e_.push_back({s, px, qty, t});
  }
  double get(Side s, Px px, Ts t) const {
    for (const auto& x : e_)
      if (x.side == s && x.px == px) return value(x, t);
    return 0.0;
  }
  // total depletion on side s at prices from the touch to `limit` (inclusive)
  double within(Side s, Px limit, Ts t) const {
    double tot = 0.0;
    for (const auto& x : e_) {
      if (x.side != s) continue;
      if ((s == Side::Sell && x.px <= limit) || (s == Side::Buy && x.px >= limit)) tot += value(x, t);
    }
    return tot;
  }
  void shift(Px d) {
    for (auto& x : e_) x.px += d;
  }
  void prune(Ts t) {
    std::size_t j = 0;
    for (std::size_t i = 0; i < e_.size(); ++i)
      if (value(e_[i], t) >= 0.5) e_[j++] = e_[i];
    e_.resize(j);
  }
  bool empty() const { return e_.empty(); }
  std::size_t size() const { return e_.size(); }

 private:
  struct E {
    Side side;
    Px px;
    double q;
    Ts t;
  };
  double value(const E& x, Ts t) const {
    if (tau_ns_ <= 0) return 0.0;
    return x.q * std::exp(-static_cast<double>(t - x.t) / tau_ns_);
  }
  double tau_ns_;
  std::vector<E> e_;
};

// ---------------------------------------------------------------- queue cancel allocation
struct QueueConfig {
  int model = 0;  // 0 = pro_rata, 1 = front_biased, 2 = back_biased
  double bias = 0.5;
};
inline double cancel_share_ahead(const QueueConfig& c, double ahead, double behind, Pcg64& rng) {
  const double tot = ahead + behind;
  if (tot <= 0.0) return 0.0;
  const double s = ahead / tot;
  switch (c.model) {
    case 1:
      return s + c.bias * (1.0 - s) * rng.uniform();
    case 2:
      return s * (1.0 - c.bias * rng.uniform());
    default:
      return s;
  }
}

// ---------------------------------------------------------------- risk
struct RiskConfig {
  Qty max_order_qty = 1'000'000'000;
  double max_notional = 1e12;
  Qty max_position = 1'000'000'000;
  double price_band_bps = 500.0;
  int max_msgs = 1'000'000;
  double msg_window_s = 1.0;
  bool kill_switch = false;
};

}  // namespace mirage
