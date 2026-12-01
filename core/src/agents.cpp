// Synthetic agents. Agents never mutate the book from inside a fill callback; they only
// update internal state and schedule kernel events.
#include "mirage/agents.hpp"

#include <algorithm>
#include <cmath>
#include <cstring>

namespace mirage {

namespace {

Px opp_best_or(const Simulation& sim, Side taker) {
  const Px b = sim.book().best(opposite(taker));
  if (b != kNoPx) return b;
  const std::int64_t m2 = sim.ref_mid2();
  return taker == Side::Buy ? (m2 + 1) / 2 : m2 / 2;
}

// ------------------------------------------------------------------ market maker
class MarketMaker final : public Agent {
 public:
  enum : std::uint32_t { kRefresh = 1, kTox = 2 };
  MarketMaker(Simulation& sim, OwnerId owner, const MarketMakerConfig& c, Pcg64 rng)
      : Agent(sim, owner), c_(c), rng_(rng) {
    marks_.assign(1024, Mark{});
  }
  const char* kind() const override { return "market_maker"; }
  Qty inventory() const override { return inv_; }

  void start(Ts t0) override {
    sim_.kernel().schedule(t0 + static_cast<Ts>(rng_.uniform() * c_.refresh_ms * 1e6), comp_, kRefresh);
  }

  void on_event(const Event& ev) override {
    if (ev.kind == kRefresh) {
      requote();
      const double jitter = 0.5 + rng_.uniform();
      sim_.kernel().schedule(sim_.now() + static_cast<Ts>(c_.refresh_ms * 1e6 * jitter), comp_, kRefresh);
    } else if (ev.kind == kTox) {
      const Mark& m = marks_[static_cast<std::size_t>(ev.a) % marks_.size()];
      const double mid = static_cast<double>(sim_.ref_mid2()) * 0.5;
      const double markout = sgn(m.side) * (mid - static_cast<double>(m.px));  // >0 good for us
      const double adverse = markout < 0 ? -markout : 0.0;
      tox_ = (1.0 - c_.tox_decay) * tox_ + c_.tox_decay * adverse;
    }
  }

  void on_fill(const Fill& f, bool maker) override {
    const Side my_side = maker ? opposite(f.taker_side) : f.taker_side;
    inv_ += sgn(my_side) * f.qty;
    if (maker && f.maker_remaining == 0) {
      if (f.maker_id == bid_id_) bid_id_ = 0;
      if (f.maker_id == ask_id_) ask_id_ = 0;
    }
    const std::size_t slot = mark_head_++ % marks_.size();
    marks_[slot] = Mark{my_side, f.px};
    sim_.kernel().schedule(sim_.now() + static_cast<Ts>(c_.tox_horizon_ms * 1e6), comp_, kTox,
                           static_cast<std::int64_t>(slot));
  }
  void on_removed(OrderId id) override {
    if (id == bid_id_) bid_id_ = 0;
    if (id == ask_id_) ask_id_ = 0;
  }

 private:
  struct Mark {
    Side side = Side::Buy;
    Px px = 0;
  };

  void requote() {
    const Book& b = sim_.book();
    Qty dummy = 0;
    const Px ob = b.best_excluding_owner(Side::Buy, owner_, &dummy);
    const Px oa = b.best_excluding_owner(Side::Sell, owner_, &dummy);
    double fair = sim_.fundamental(sim_.now());
    const bool informed = std::isfinite(fair);
    if (informed) {
      // synthetic mode: quote around the latent fundamental; stale quotes of others that
      // the new quote crosses are taken (plain limit orders, no clamping).
    } else if (ob != kNoPx && oa != kNoPx) {
      fair = 0.5 * static_cast<double>(ob + oa);
    } else {
      fair = 0.5 * static_cast<double>(sim_.ref_mid2());
    }
    if (fair <= 0) return;
    const double s2 = c_.sigma_ticks * c_.sigma_ticks;
    const double qn = static_cast<double>(inv_) / std::max(1.0, c_.inventory_unit_lots);
    const double r = fair - qn * c_.gamma * s2 * c_.horizon_s;
    double half = c_.gamma * s2 * c_.horizon_s * 0.5 + std::log1p(c_.gamma / c_.k) / c_.gamma;
    half = std::max(half, c_.min_half_spread_ticks) * (1.0 + c_.tox_sensitivity * tox_);
    Px nb = static_cast<Px>(std::floor(r - half));
    Px na = static_cast<Px>(std::ceil(r + half));
    if (!informed && oa != kNoPx && nb >= oa) nb = oa - 1;
    if (!informed && ob != kNoPx && na <= ob) na = ob + 1;
    if (na <= nb) na = nb + 1;
    const Qty size = std::max<Qty>(
        1, static_cast<Qty>(std::llround(static_cast<double>(c_.quote_lots) * sim_.agent_scale())));
    const bool want_bid = inv_ < c_.max_inventory_lots;
    const bool want_ask = inv_ > -c_.max_inventory_lots;
    const OrdType t = informed ? OrdType::Limit : OrdType::PostOnly;
    update(Side::Buy, bid_id_, bid_px_, want_bid, nb, size, t);
    update(Side::Sell, ask_id_, ask_px_, want_ask, na, size, t);
  }

  void update(Side s, OrderId& id, Px& px, bool want, Px target, Qty size, OrdType type) {
    if (id != 0) {
      const OrderNode* n = sim_.book().find(id);
      if (!n) {
        id = 0;
      } else if (!want || n->px != target) {
        sim_.agent_cancel(owner_, id);
        id = 0;
      } else {
        return;  // keep queue priority
      }
    }
    if (!want || target <= 0) return;
    id = sim_.agent_submit(owner_, s, type, target, size);
    px = target;
  }

  MarketMakerConfig c_;
  Pcg64 rng_;
  Qty inv_ = 0;
  OrderId bid_id_ = 0, ask_id_ = 0;
  Px bid_px_ = 0, ask_px_ = 0;
  double tox_ = 0.0;
  std::vector<Mark> marks_;
  std::size_t mark_head_ = 0;
};

// ------------------------------------------------------------------ momentum
class Momentum final : public Agent {
 public:
  enum : std::uint32_t { kCandidate = 1 };
  Momentum(Simulation& sim, OwnerId owner, const MomentumConfig& c, Pcg64 rng)
      : Agent(sim, owner), c_(c), rng_(rng) {}
  const char* kind() const override { return "momentum"; }
  Qty inventory() const override { return inv_; }

  void start(Ts t0) override {
    t_exc_ = t0;
    schedule_candidate();
  }

  void on_event(const Event& ev) override {
    if (ev.kind != kCandidate || static_cast<std::uint64_t>(ev.a) != gen_) return;
    double lam_star;
    std::memcpy(&lam_star, &ev.b, sizeof lam_star);
    if (rng_.uniform() * lam_star <= lambda(sim_.now())) fire();
    schedule_candidate();
  }

  void on_top(const TopMsg& m) override {
    if (!m.l1.valid()) return;
    const double mid = 0.5 * static_cast<double>(m.l1.mid2());
    if (!init_) {
      ewma_ = prev_ = mid;
      t_mid_ = m.ts;
      init_ = true;
      return;
    }
    const double dt = static_cast<double>(m.ts - t_mid_) * 1e-9;
    const double w = 1.0 - std::exp(-dt / c_.lookback_s);
    ewma_ += w * (prev_ - ewma_);
    t_mid_ = m.ts;
    const double move = std::abs(mid - prev_);
    prev_ = mid;
    if (move >= c_.move_threshold_ticks) {
      excite_ = excite_now(m.ts) + c_.alpha * c_.beta;
      t_exc_ = m.ts;
      schedule_candidate();
    }
  }

  void on_fill(const Fill& f, bool maker) override {
    const Side my_side = maker ? opposite(f.taker_side) : f.taker_side;
    inv_ += sgn(my_side) * f.qty;
  }

 private:
  double excite_now(Ts t) const {
    return excite_ * std::exp(-c_.beta * static_cast<double>(t - t_exc_) * 1e-9);
  }
  double lambda(Ts t) const { return sim_.agent_scale() * (c_.mu + excite_now(t)); }
  void schedule_candidate() {
    const double ls = lambda(sim_.now());
    ++gen_;
    if (ls <= 1e-12) return;
    const double dt = rng_.exponential(ls);
    std::int64_t bits;
    std::memcpy(&bits, &ls, sizeof bits);
    sim_.kernel().schedule(sim_.now() + static_cast<Ts>(dt * 1e9), comp_, kCandidate,
                           static_cast<std::int64_t>(gen_), bits);
  }
  void fire() {
    if (!init_) return;
    const double dir = prev_ - ewma_;
    if (std::abs(dir) < 0.25) return;
    const Side s = dir > 0 ? Side::Buy : Side::Sell;
    const Qty size =
        std::max<Qty>(1, static_cast<Qty>(std::llround(rng_.lognormal(c_.size_mu, c_.size_sigma))));
    const Px lim = opp_best_or(sim_, s) + sgn(s) * c_.max_slip_ticks;
    sim_.agent_submit(owner_, s, OrdType::IOC, lim, size);
  }

  MomentumConfig c_;
  Pcg64 rng_;
  double excite_ = 0.0;
  Ts t_exc_ = 0;
  std::uint64_t gen_ = 0;
  bool init_ = false;
  double ewma_ = 0.0, prev_ = 0.0;
  Ts t_mid_ = 0;
  Qty inv_ = 0;
};

// ------------------------------------------------------------------ noise
class Noise final : public Agent {
 public:
  enum : std::uint32_t { kMarket = 1, kLimit = 2, kCancel = 3 };
  Noise(Simulation& sim, OwnerId owner, const NoiseConfig& c, Pcg64 rng)
      : Agent(sim, owner), c_(c), rng_(rng) {
    resting_.reserve(static_cast<std::size_t>(c.max_resting) + 8);
  }
  const char* kind() const override { return "noise"; }
  Qty inventory() const override { return inv_; }

  void start(Ts t0) override {
    sched(kMarket, c_.market_rate, t0);
    sched(kLimit, c_.limit_rate, t0);
    sched(kCancel, c_.cancel_rate, t0);
  }

  void on_event(const Event& ev) override {
    switch (ev.kind) {
      case kMarket: {
        const Side s = rng_.bernoulli(0.5) ? Side::Buy : Side::Sell;
        const Qty q = size();
        const Px lim = opp_best_or(sim_, s) + sgn(s) * c_.max_slip_ticks;
        sim_.agent_submit(owner_, s, OrdType::IOC, lim, q);
        sched(kMarket, c_.market_rate, sim_.now());
        break;
      }
      case kLimit: {
        const Side s = rng_.bernoulli(0.5) ? Side::Buy : Side::Sell;
        const Book& b = sim_.book();
        Px touch = b.best(s);
        if (touch == kNoPx) {
          const std::int64_t m2 = sim_.ref_mid2();
          touch = s == Side::Buy ? m2 / 2 - 1 : (m2 + 1) / 2 + 1;
        }
        const Px k = rng_.geometric(c_.depth_p);
        const Px px = touch - sgn(s) * k;
        const OrderId id = sim_.agent_submit(owner_, s, OrdType::PostOnly, px, size());
        if (id) {
          resting_.push_back(id);
          if (static_cast<int>(resting_.size()) > c_.max_resting) {
            sim_.agent_cancel(owner_, resting_.front());
            resting_.erase(resting_.begin());
          }
        }
        sched(kLimit, c_.limit_rate, sim_.now());
        break;
      }
      case kCancel: {
        if (!resting_.empty()) {
          const std::size_t i = static_cast<std::size_t>(rng_.below(resting_.size()));
          sim_.agent_cancel(owner_, resting_[i]);
          resting_[i] = resting_.back();
          resting_.pop_back();
        }
        sched(kCancel, c_.cancel_rate, sim_.now());
        break;
      }
      default:
        break;
    }
  }

  void on_fill(const Fill& f, bool maker) override {
    const Side my_side = maker ? opposite(f.taker_side) : f.taker_side;
    inv_ += sgn(my_side) * f.qty;
    if (maker && f.maker_remaining == 0) drop(f.maker_id);
  }
  void on_removed(OrderId id) override { drop(id); }

 private:
  void drop(OrderId id) {
    for (std::size_t i = 0; i < resting_.size(); ++i) {
      if (resting_[i] == id) {
        resting_[i] = resting_.back();
        resting_.pop_back();
        return;
      }
    }
  }
  Qty size() {
    return std::max<Qty>(1, static_cast<Qty>(std::llround(rng_.lognormal(c_.size_mu, c_.size_sigma))));
  }
  void sched(std::uint32_t k, double rate, Ts from) {
    const double r = rate * sim_.agent_scale();
    if (r <= 1e-12) return;
    sim_.kernel().schedule(from + static_cast<Ts>(rng_.exponential(r) * 1e9), comp_, k);
  }

  NoiseConfig c_;
  Pcg64 rng_;
  std::vector<OrderId> resting_;
  Qty inv_ = 0;
};

}  // namespace

std::unique_ptr<Agent> make_market_maker(Simulation& sim, OwnerId owner, const MarketMakerConfig& c,
                                         Pcg64 rng) {
  return std::make_unique<MarketMaker>(sim, owner, c, rng);
}
std::unique_ptr<Agent> make_momentum(Simulation& sim, OwnerId owner, const MomentumConfig& c, Pcg64 rng) {
  return std::make_unique<Momentum>(sim, owner, c, rng);
}
std::unique_ptr<Agent> make_noise(Simulation& sim, OwnerId owner, const NoiseConfig& c, Pcg64 rng) {
  return std::make_unique<Noise>(sim, owner, c, rng);
}

}  // namespace mirage
