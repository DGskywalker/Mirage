// Historical replay feed. See docs/design/02_queue_position.md and 06_reactive_replay.md.
#include <cmath>

#include "mirage/simulation.hpp"

namespace mirage {

namespace {
// strictly better price for side s
inline bool better(Side s, Px a, Px b) { return s == Side::Buy ? a > b : a < b; }
}  // namespace

HistoricalFeed::HistoricalFeed(Simulation& sim, Pcg64 rng) : sim_(sim), rng_(rng) {
  scratch_.reserve(4096);
  delayed_q_.reserve(1024);
}

void HistoricalFeed::start() {
  const auto& h = sim_.hist();
  if (!h.ts.empty()) sim_.kernel().schedule(h.ts[0], sim_.feed_comp(), kNext, 0);
}

void HistoricalFeed::on_event(const Event& ev) {
  const auto& h = sim_.hist();
  if (ev.kind == kNext) {
    const auto i = static_cast<std::size_t>(ev.a);
    cursor_ = i;
    apply(i);
    if (i + 1 < h.ts.size())
      sim_.kernel().schedule(h.ts[i + 1], sim_.feed_comp(), kNext, static_cast<std::int64_t>(i + 1));
  } else if (ev.kind == kDelayed) {
    const Delayed d = delayed_q_[static_cast<std::size_t>(ev.a)];
    on_trade(sim_.now(), d.side, d.px, d.qty, true);
    HistMsg m{sim_.now(), HistKind::DelayedTrade, d.side, d.px + shift_, d.qty, sim_.market_l1()};
    sim_.bus().hist.publish(m);
  }
  sim_.touch();
}

void HistoricalFeed::apply(std::size_t i) {
  const auto& h = sim_.hist();
  const Ts ts = h.ts[i];
  const auto kind = static_cast<HistKind>(h.kind[i]);
  const auto side = static_cast<Side>(h.side[i]);
  switch (kind) {
    case HistKind::Top:
      on_top(ts, side, h.px[i], h.qty[i]);
      break;
    case HistKind::Trade:
      on_trade(ts, side, h.px[i], h.qty[i], false);
      break;
    case HistKind::Snapshot:
      on_snapshot(ts, static_cast<std::size_t>(h.aux[i]), static_cast<std::size_t>(h.qty[i]));
      break;
    default:
      break;
  }
  HistMsg m{ts, kind, side, kind == HistKind::Snapshot ? 0 : h.px[i] + shift_, h.qty[i], sim_.market_l1()};
  sim_.bus().hist.publish(m);
}

Qty HistoricalFeed::target_for(Side s, Px px, Qty q, Ts ts) const {
  if (sim_.naive()) return q;
  const double d = sim_.ledger().get(s, px, ts);
  const Qty t = q - static_cast<Qty>(std::llround(d));
  return t > 0 ? t : 0;
}

void HistoricalFeed::on_top(Ts ts, Side s, Px p, Qty q) {
  Book& b = sim_.book();
  const Px pp = p + shift_;
  clear_through(s, pp);
  // Stale historical liquidity on the other side that the new touch crosses.
  const Side o = opposite(s);
  for (Px x = b.best(o); x != kNoPx && crosses(s, x, pp);) {
    const Px nx = b.next_worse(o, x);
    clear_hist_level(o, x);
    x = nx;
  }
  set_level(s, pp, target_for(s, pp, q, ts));
  if (sim_.naive()) sim_.shadow_on_top();
}

void HistoricalFeed::clear_through(Side s, Px px) {
  Book& b = sim_.book();
  for (Px x = b.best(s); x != kNoPx && better(s, x, px);) {
    const Px nx = b.next_worse(s, x);
    clear_hist_level(s, x);
    x = nx;
  }
}

void HistoricalFeed::clear_hist_level(Side s, Px px) {
  const Qty h = sim_.book().level_cls_qty(s, px, OwnerClass::Hist);
  if (h > 0) reduce_hist(s, px, h);
}

void HistoricalFeed::set_level(Side s, Px px, Qty target) {
  const Qty h = sim_.book().level_cls_qty(s, px, OwnerClass::Hist);
  if (target > h) {
    add_hist(s, px, target - h);
  } else if (target < h) {
    reduce_hist(s, px, h - target);
  }
}

void HistoricalFeed::add_hist(Side s, Px px, Qty q) {
  if (q <= 0 || px <= 0) return;
  Book& b = sim_.book();
  const Side o = opposite(s);
  const Px ob = b.best(o);
  if (ob != kNoPx && crosses(s, ob, px)) {
    // Stale historical liquidity in the way is removed; agents' and (reactive) our own
    // resting orders are genuinely traded against.
    for (Px x = b.best(o); x != kNoPx && crosses(s, x, px);) {
      const Px nx = b.next_worse(o, x);
      clear_hist_level(o, x);
      x = nx;
    }
    if (!sim_.naive()) {
      const Qty got = sim_.matcher().take_mask(s, px, q, kMaskAgent | kMaskOwn, sim_.now(), next_id(), sim_);
      q -= got;
    }
    if (q <= 0) return;
    // If non-historical liquidity still crosses (naive mode never has any), do not rest.
    const Px ob2 = b.best(o);
    if (ob2 != kNoPx && crosses(s, ob2, px)) return;
  }
  const Level* L = b.level(s, px);
  if (L && L->tail != kNil && b.node(L->tail).cls == OwnerClass::Hist) {
    b.grow_idx(L->tail, q);
  } else {
    b.add(next_id(), s, px, q, kHistOwner, OwnerClass::Hist, sim_.now());
  }
}

void HistoricalFeed::reduce_hist(Side s, Px px, Qty d) {
  Book& b = sim_.book();
  const Level* L = b.level(s, px);
  if (!L || d <= 0) return;
  const Qty before = L->cls_qty[static_cast<int>(OwnerClass::Hist)];
  if (d > before) d = before;
  if (d <= 0) return;
  auto reduce_backwards = [&](std::uint32_t from, std::uint32_t stop, Qty amount) {
    std::uint32_t i = from;
    while (i != kNil && i != stop && amount > 0) {
      const OrderNode& n = b.node(i);
      const std::uint32_t pv = n.prev;
      if (n.cls == OwnerClass::Hist) {
        const Qty take = std::min(amount, n.qty);
        b.reduce_idx(i, take);
        amount -= take;
      }
      i = pv;
    }
    return amount;
  };
  if (sim_.naive()) {
    if (sim_.has_shadow_at(s, px)) sim_.shadow_on_decrease(s, px, before, d);
    reduce_backwards(L->tail, kNil, d);
    return;
  }
  const std::uint32_t own = sim_.first_own_at(s, px);
  if (own == kNil) {
    reduce_backwards(L->tail, kNil, d);
    return;
  }
  Qty ahead = 0;
  for (auto i = L->head; i != own && i != kNil; i = b.node(i).next)
    if (b.node(i).cls == OwnerClass::Hist) ahead += b.node(i).qty;
  const Qty behind = before - ahead;
  const double sh = cancel_share_ahead(sim_.config().queue, static_cast<double>(ahead),
                                       static_cast<double>(behind), sim_.queue_rng());
  Qty da = static_cast<Qty>(std::llround(static_cast<double>(d) * sh));
  da = std::max(da, d - behind);
  da = std::min(da, std::min(ahead, d));
  const Qty db = d - da;
  // behind: from the tail backwards down to (not including) our order
  const Qty left_b = reduce_backwards(L->tail, own, db);
  // ahead: from just in front of our order towards the head
  const std::uint32_t own_prev = b.node(own).prev;
  const Qty left_a = reduce_backwards(own_prev, kNil, da + left_b);
  if (left_a > 0) reduce_backwards(L->tail, kNil, left_a);
}

void HistoricalFeed::on_trade(Ts ts, Side a, Px p, Qty q, bool retry) {
  const Px pp = p + shift_;
  Matcher& m = sim_.matcher();
  if (sim_.naive()) {
    sim_.shadow_on_trade(a, pp, q, ts);
    const Qty got = m.take_mask(a, pp, q, kMaskAll, ts, next_id(), sim_);
    if (got < q) {
      ++dropped_;
      dropped_qty_ += q - got;
    }
    sim_.note_hist_print(ts, pp, q, a);
    return;
  }
  const Qty own0 = sim_.own_hist_fills();
  const Qty got = m.take_mask(a, pp, q, kMaskAll, ts, next_id(), sim_);
  const Qty own_got = sim_.own_hist_fills() - own0;
  const double rho = sim_.rho();
  const Qty extra = static_cast<Qty>(std::llround((1.0 - rho) * static_cast<double>(own_got)));
  if (extra > 0) m.take_mask(a, pp, extra, kMaskHist, ts, next_id(), sim_);
  Qty leftover = q - got;
  if (leftover <= 0) return;
  const Side ps = opposite(a);
  const auto& rc = sim_.config().react;
  const double dep = sim_.ledger().within(ps, pp, ts);
  if (dep >= 0.5 && rng_.bernoulli(rho)) {
    const double tot = rc.p_reroute + rc.p_delay + rc.p_cancel;
    const double u = rng_.uniform() * (tot > 0 ? tot : 1.0);
    if (u < rc.p_reroute) {
      ++rerouted_;
      const Px lim = pp + sgn(a) * rc.reroute_ticks;
      const Qty g2 = m.take_mask(a, lim, leftover, kMaskAll, ts, next_id(), sim_);
      leftover -= g2;
    } else if (u < rc.p_reroute + rc.p_delay && !retry) {
      ++delayed_;
      delayed_q_.push_back(Delayed{a, p, leftover});
      const Ts dt = static_cast<Ts>(rng_.exponential(1.0 / (rc.delay_mean_ms * 1e6)));
      sim_.kernel().schedule(ts + dt, sim_.feed_comp(), kDelayed,
                             static_cast<std::int64_t>(delayed_q_.size() - 1));
      leftover = 0;
    } else {
      ++cancelled_;
      leftover = 0;
    }
  }
  if (leftover > 0) {
    ++dropped_;
    dropped_qty_ += leftover;
  }
}

void HistoricalFeed::on_snapshot(Ts ts, std::size_t off, std::size_t n) {
  const auto& h = sim_.hist();
  Px deepest[2] = {kNoPx, kNoPx};
  for (std::size_t k = off; k < off + n && k < h.snap_px.size(); ++k) {
    const auto s = static_cast<Side>(h.snap_side[k]);
    const Px pp = h.snap_px[k] + shift_;
    const int si = static_cast<int>(s);
    if (deepest[si] == kNoPx || better(s, deepest[si], pp)) deepest[si] = pp;
    // never let a snapshot level overwrite the current historical touch or cross it
    const Px touch = sim_.book().best_masked(s, kMaskHist);
    if (touch != kNoPx && !better(s, touch, pp)) continue;
    set_level(s, pp, target_for(s, pp, h.snap_qty[k], ts));
  }
  Book& b = sim_.book();
  for (Side s : {Side::Buy, Side::Sell}) {
    const Px d = deepest[static_cast<int>(s)];
    if (d == kNoPx) continue;
    for (Px x = b.next_worse(s, d); x != kNoPx;) {
      const Px nx = b.next_worse(s, x);
      clear_hist_level(s, x);
      x = nx;
    }
  }
}

void HistoricalFeed::apply_shift(Px delta) {
  if (delta == 0) return;
  Book& b = sim_.book();
  scratch_.clear();
  b.collect_class(OwnerClass::Hist, scratch_);
  struct T {
    Side s;
    Px px;
    Qty q;
  };
  std::vector<T> tmp;
  tmp.reserve(scratch_.size());
  for (OrderId id : scratch_) {
    const OrderNode* n = b.find(id);
    if (n) tmp.push_back(T{n->side, n->px, n->qty});
  }
  for (OrderId id : scratch_) b.cancel(id);
  shift_ += delta;
  sim_.ledger().shift(delta);
  for (const T& t : tmp) add_hist(t.s, t.px + delta, t.q);
}

}  // namespace mirage
