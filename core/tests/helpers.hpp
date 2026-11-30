#pragma once
#include <vector>

#include "mirage/simulation.hpp"

namespace mirage::test {

struct NullSink {
  std::vector<Fill> fills;
  std::vector<OrderId> removed;
  void on_fill(const Fill& f) { fills.push_back(f); }
  void on_maker_removed(const OrderNode& n, Reject) { removed.push_back(n.id); }
};

// Build a small, fully deterministic SYNTHETIC historical stream around `mid` ticks:
// a touch update on each side, then a random walk of touch updates, trades and snapshots.
inline HistData synthetic_history(std::uint64_t seed, int n_events, Px mid = 700000, Ts t0 = 1'000'000'000'000) {
  HistData h;
  Pcg64 rng(seed, 7);
  Px bid = mid - 1, ask = mid;
  Ts t = t0;
  auto push = [&](std::uint8_t kind, Side s, Px px, Qty q, std::int64_t aux = 0) {
    h.ts.push_back(t);
    h.kind.push_back(kind);
    h.side.push_back(static_cast<std::uint8_t>(s));
    h.px.push_back(px);
    h.qty.push_back(q);
    h.aux.push_back(aux);
  };
  auto snapshot = [&]() {
    const auto off = static_cast<std::int64_t>(h.snap_px.size());
    int cnt = 0;
    for (int k = 1; k <= 20; ++k) {
      h.snap_side.push_back(0);
      h.snap_px.push_back(bid - k);
      h.snap_qty.push_back(200 + 37 * k);
      h.snap_side.push_back(1);
      h.snap_px.push_back(ask + k);
      h.snap_qty.push_back(210 + 31 * k);
      cnt += 2;
    }
    push(2, Side::Buy, 0, cnt, off);
  };
  push(0, Side::Buy, bid, 1500);
  push(0, Side::Sell, ask, 1400);
  snapshot();
  for (int i = 0; i < n_events; ++i) {
    t += 1'000'000 + static_cast<Ts>(rng.below(20'000'000));
    const double u = rng.uniform();
    if (u < 0.45) {
      const Side s = rng.bernoulli(0.5) ? Side::Buy : Side::Sell;
      push(0, s, s == Side::Buy ? bid : ask, 200 + static_cast<Qty>(rng.below(3000)));
    } else if (u < 0.8) {
      const Side a = rng.bernoulli(0.5) ? Side::Buy : Side::Sell;
      push(1, a, a == Side::Buy ? ask : bid, 1 + static_cast<Qty>(rng.below(600)));
    } else if (u < 0.97) {
      const int d = rng.bernoulli(0.5) ? 1 : -1;
      bid += d;
      ask += d;
      push(0, Side::Buy, bid, 300 + static_cast<Qty>(rng.below(2000)));
      push(0, Side::Sell, ask, 300 + static_cast<Qty>(rng.below(2000)));
    } else {
      snapshot();
    }
  }
  return h;
}

inline SimConfig base_config(double rho, std::uint64_t seed = 42) {
  SimConfig c;
  c.seed = seed;
  c.rho = rho;
  c.mode = 0;
  c.impact.enabled = true;
  c.impact.g0_ticks = 1.0;
  c.mm.count = 2;
  c.mom.count = 1;
  c.noise.count = 1;
  c.mm.quote_lots = 500;
  return c;
}

}  // namespace mirage::test
