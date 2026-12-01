#include "mirage/simulation.hpp"

#include <algorithm>
#include <cmath>
#include <string>

#include "mirage/agents.hpp"

namespace mirage {

namespace {
inline bool better(Side s, Px a, Px b) { return s == Side::Buy ? a > b : a < b; }
inline bool same_l1(const L1& a, const L1& b) {
  return a.bid == b.bid && a.ask == b.ask && a.bid_qty == b.bid_qty && a.ask_qty == b.ask_qty;
}
constexpr OrderId kOwnIdBase = 1ull << 62;
}  // namespace

Simulation::Simulation(const SimConfig& cfg)
    : cfg_(cfg),
      rho_(std::clamp(cfg.rho, 0.0, 1.0)),
      naive_(cfg.mode == 0 && std::clamp(cfg.rho, 0.0, 1.0) <= 0.0),
      kernel_(1 << 16),
      book_(cfg.book_log2, 1 << 15),
      matcher_(book_, cfg.inst, cfg.stp),
      recorder_(bus_),
      latency_(cfg.latency, derive_rng(cfg.seed, "latency")),
      fees_model_(cfg.fees),
      impact_(cfg.impact),
      ledger_(cfg.react.resilience_s),
      risk_(cfg.risk),
      queue_rng_(derive_rng(cfg.seed, "queue")),
      fund_rng_(derive_rng(cfg.seed, "fundamental")) {
  comp_ = kernel_.add_component(this);
  if (cfg_.mode == 0) {
    feed_ = std::make_unique<HistoricalFeed>(*this, derive_rng(cfg_.seed, "replay"));
    feed_comp_ = kernel_.add_component(feed_.get());
  }
  // Agents exist only when their intensity is non-zero: at rho = 0 in hybrid mode none is
  // ever created or scheduled (the rho = 0 guarantee).
  if (agent_scale() > 0.0) {
    OwnerId next = kFirstAgentOwner;
    auto add = [&](std::unique_ptr<Agent> a) {
      a->set_comp(kernel_.add_component(a.get()));
      agent_by_owner_.push_back(a.get());
      agents_.push_back(std::move(a));
      ++next;
    };
    for (int i = 0; i < cfg_.mm.count; ++i)
      add(make_market_maker(*this, next, cfg_.mm, derive_rng(cfg_.seed, "mm/" + std::to_string(i))));
    for (int i = 0; i < cfg_.mom.count; ++i)
      add(make_momentum(*this, next, cfg_.mom, derive_rng(cfg_.seed, "momentum/" + std::to_string(i))));
    for (int i = 0; i < cfg_.noise.count; ++i)
      add(make_noise(*this, next, cfg_.noise, derive_rng(cfg_.seed, "noise/" + std::to_string(i))));
  }
  md_ring_.assign(4096, {0, L1{}});
  own_.reserve(8192);
  fills_.reserve(8192);
  shadow_working_.reserve(1024);
  scratch_idx_.reserve(1024);
  if (cfg_.record_prints) prints_.reserve(1 << 18);
  if (cfg_.record_mids) mids_.reserve(1 << 18);
  if (cfg_.mode == 1) last_valid_mid2_ = 2 * cfg_.synthetic_mid;
}

Simulation::~Simulation() = default;

void Simulation::load_history(HistData data) { hist_ = std::move(data); }

void Simulation::start(Ts t0) {
  if (started_) return;
  started_ = true;
  Ts clock0 = t0;
  if (!hist_.ts.empty()) clock0 = std::min(clock0, hist_.ts.front());
  kernel_.reset_clock(clock0);
  last_channel_ = clock0;
  if (feed_) feed_->start();
  for (auto& a : agents_) a->start(t0);
  last_top_ = market_l1();
}

void Simulation::run_until(Ts t) { kernel_.run_until(t); }

std::int64_t Simulation::ref_mid2() const {
  const L1 m = market_l1();
  if (m.valid()) return m.mid2();
  if (last_valid_mid2_ > 0) return last_valid_mid2_;
  if (m.bid != kNoPx) return 2 * m.bid + 1;
  if (m.ask != kNoPx) return 2 * m.ask - 1;
  return 2 * cfg_.synthetic_mid;
}

double Simulation::fundamental(Ts t) {
  if (cfg_.mode != 1 || cfg_.fundamental_sigma_ticks <= 0.0) return std::nan("");
  const double s2 = cfg_.fundamental_sigma_ticks * cfg_.fundamental_sigma_ticks;
  const double js = std::clamp(cfg_.fundamental_jump_share, 0.0, 0.99);
  const double lam = std::max(cfg_.fundamental_jump_rate, 1e-9);
  const double jump_sd = std::sqrt(s2 * js / lam);
  if (!fund_init_) {
    fund_init_ = true;
    fund_ = static_cast<double>(cfg_.synthetic_mid);
    fund_t_ = t;
    fund_next_jump_ = t + static_cast<Ts>(fund_rng_.exponential(lam) * 1e9);
    return fund_;
  }
  if (t <= fund_t_) return fund_;
  while (js > 0.0 && fund_next_jump_ <= t) {
    fund_ += jump_sd * fund_rng_.normal();
    fund_next_jump_ += std::max<Ts>(1, static_cast<Ts>(fund_rng_.exponential(lam) * 1e9));
  }
  const double dt = static_cast<double>(t - fund_t_) * 1e-9;
  fund_ += std::sqrt(s2 * (1.0 - js) * dt) * fund_rng_.normal();
  fund_t_ = t;
  return fund_;
}

void Simulation::touch() {
  const L1 t = market_l1();
  if (same_l1(t, last_top_)) return;
  last_top_ = t;
  if (t.valid()) last_valid_mid2_ = t.mid2();
  md_ring_[md_head_] = {kernel_.now(), t};
  md_head_ = (md_head_ + 1) % md_ring_.size();
  if (md_count_ < md_ring_.size()) ++md_count_;
  if (cfg_.record_mids && t.valid())
    mids_.push_back(MidRec{kernel_.now(), t.mid2(), t.bid, t.ask, t.bid_qty, t.ask_qty});
  const TopMsg m{kernel_.now(), t};
  bus_.top.publish(m);
  for (auto& a : agents_) a->on_top(m);
}

L1 Simulation::strategy_l1() const {
  const Ts cutoff = kernel_.now() - latency_.md();
  L1 best =
      md_count_ ? md_ring_[(md_head_ + md_ring_.size() - md_count_) % md_ring_.size()].second : market_l1();
  for (std::size_t k = 1; k <= md_count_; ++k) {
    const auto& e = md_ring_[(md_head_ + md_ring_.size() - k) % md_ring_.size()];
    if (e.first <= cutoff) {
      best = e.second;
      break;
    }
  }
  if (md_count_ == 0) best = market_l1();
  return best;
}

Ts Simulation::channel_time(Ts lat) {
  Ts t = kernel_.now() + lat;
  if (t <= last_channel_) t = last_channel_ + 1;  // per-session FIFO channel
  last_channel_ = t;
  return t;
}

std::size_t Simulation::own_index(OrderId id) const {
  if (id <= kOwnIdBase) return own_.size();
  const auto i = static_cast<std::size_t>(id - kOwnIdBase - 1);
  return i < own_.size() ? i : own_.size();
}

const OwnOrderState* Simulation::order(OrderId id) const {
  const auto i = own_index(id);
  return i < own_.size() ? &own_[i] : nullptr;
}

Qty Simulation::open_qty(Side s) const {
  Qty q = 0;
  for (const auto& o : own_)
    if (o.side == s && (o.status == OwnStatus::InFlight || o.status == OwnStatus::Working))
      q += o.qty - o.filled;
  return q;
}

Qty Simulation::queue_ahead(OrderId id) const {
  const auto* o = order(id);
  if (!o || o->status != OwnStatus::Working) return 0;
  if (o->shadow) return o->ahead;
  return book_.queue_ahead(id);
}

Qty Simulation::agent_inventory(std::size_t i) const {
  return i < agents_.size() ? agents_[i]->inventory() : 0;
}

void Simulation::publish_order(const OwnOrderState& o, OrderEv ev, Reject why) {
  OrderMsg m{kernel_.now(), o.id, ev, why, o.side, o.type, o.px, o.qty};
  bus_.orders.publish(m);
}

OrderId Simulation::submit(Side side, OrdType type, Px px, Qty qty) {
  OwnOrderState o;
  o.id = kOwnIdBase + own_.size() + 1;
  o.side = side;
  o.type = type;
  o.px = type == OrdType::Market ? 0 : px;
  o.qty = qty;
  o.submit_ts = kernel_.now();
  const L1 m = market_l1();
  const std::int64_t mid2 = m.valid() ? m.mid2() : ref_mid2();
  const Reject r = risk_.check(side, type, o.px, qty, mid2, cfg_.inst.tick_size, cfg_.inst.lot_size,
                               position_, open_qty(Side::Buy), open_qty(Side::Sell), kernel_.now());
  own_.push_back(o);
  OwnOrderState& ref = own_.back();
  publish_order(ref, OrderEv::Submitted, Reject::None);
  if (r != Reject::None) {
    own_done(ref, OwnStatus::Rejected, r);
    return ref.id;
  }
  ref.arrive_ts = channel_time(latency_.submit());
  kernel_.schedule(ref.arrive_ts, comp_, kOwnArrive, static_cast<std::int64_t>(own_.size() - 1));
  return ref.id;
}

bool Simulation::cancel(OrderId id) {
  const auto i = own_index(id);
  if (i >= own_.size()) return false;
  OwnOrderState& o = own_[i];
  if (o.status != OwnStatus::InFlight && o.status != OwnStatus::Working) return false;
  if (o.cancel_requested) return true;
  o.cancel_requested = true;
  risk_.note_cancel(kernel_.now());
  kernel_.schedule(channel_time(latency_.cancel()), comp_, kOwnCancel, static_cast<std::int64_t>(i));
  return true;
}

std::vector<OwnFillRec> Simulation::drain_fills() {
  std::vector<OwnFillRec> out;
  out.swap(fills_);
  fills_.reserve(1024);
  return out;
}

void Simulation::on_event(const Event& ev) {
  switch (ev.kind) {
    case kOwnArrive:
      own_arrive(static_cast<std::size_t>(ev.a));
      break;
    case kOwnCancel:
      own_cancel_arrive(static_cast<std::size_t>(ev.a));
      break;
    case kImpactTick:
      impact_tick();
      break;
    default:
      break;
  }
  touch();
}

void Simulation::own_done(OwnOrderState& o, OwnStatus st, Reject why) {
  o.status = st;
  o.reason = why;
  o.done_ts = kernel_.now();
  OrderEv ev = OrderEv::Done;
  if (st == OwnStatus::Cancelled) ev = OrderEv::Cancelled;
  if (st == OwnStatus::Rejected) ev = OrderEv::Rejected;
  publish_order(o, ev, why);
}

void Simulation::own_fill(OwnOrderState& o, Ts ts, Px px, Qty q, bool maker, bool invisible, const Fill* f) {
  if (q <= 0) return;
  o.filled += q;
  o.notional += static_cast<double>(px) * static_cast<double>(q);
  const double notional =
      static_cast<double>(px) * cfg_.inst.tick_size * static_cast<double>(q) * cfg_.inst.lot_size;
  const double fee = fees_model_.fee(notional, maker);
  fees_ += fee;
  position_ += sgn(o.side) * q;
  cash_ -= sgn(o.side) * notional + fee;
  fills_.push_back(OwnFillRec{ts, o.id, o.side, px, q, maker, invisible, fee});
  Fill ff;
  if (f) {
    ff = *f;
  } else {
    ff.ts = ts;
    ff.px = px;
    ff.qty = q;
    ff.taker_side = maker ? opposite(o.side) : o.side;
    ff.taker_id = maker ? 0 : o.id;
    ff.maker_id = maker ? o.id : 0;
    ff.taker_cls = maker ? OwnerClass::Hist : OwnerClass::Own;
    ff.maker_cls = maker ? OwnerClass::Own : OwnerClass::Hist;
  }
  bus_.own_fills.publish(OwnFillMsg{ff, maker, invisible, fee});
  if (!maker && !invisible) {
    impact_.record(ts, sgn(o.side), q);
    schedule_impact();
  }
  if (o.filled >= o.qty) own_done(o, OwnStatus::Filled, Reject::None);
}

void Simulation::own_arrive(std::size_t idx) {
  OwnOrderState& o = own_[idx];
  if (o.status != OwnStatus::InFlight) return;
  OrderRequest req{o.id, kOwnOwner, OwnerClass::Own, o.side, o.type, o.px, o.qty, kernel_.now()};
  const Reject v = matcher_.validate(req);
  if (v != Reject::None) {
    own_done(o, OwnStatus::Rejected, v);
    return;
  }
  if (naive_) {
    const Side ms = opposite(o.side);
    const Px opp = book_.best(ms);
    const bool has_limit = o.type != OrdType::Market;
    if (o.type == OrdType::PostOnly && opp != kNoPx && crosses(o.side, opp, o.px)) {
      own_done(o, OwnStatus::Rejected, Reject::WouldCross);
      return;
    }
    if (o.type == OrdType::FOK &&
        matcher_.fillable(o.side, o.px, true, kOwnOwner, kMaskHist | kMaskAgent, o.qty) < o.qty) {
      own_done(o, OwnStatus::Rejected, Reject::FokUnfillable);
      return;
    }
    if (o.type != OrdType::PostOnly) {
      // Invisible taking: walk the book read-only, nothing is removed (naive backtest).
      matcher_.peek_take(o.side, o.px, has_limit, o.qty, kOwnOwner, kMaskHist | kMaskAgent,
                         [&](Px p, Qty q) { own_fill(o, kernel_.now(), p, q, false, true, nullptr); });
    }
    if (o.status != OwnStatus::InFlight) return;  // fully filled
    if (o.type == OrdType::Limit || o.type == OrdType::PostOnly) {
      o.status = OwnStatus::Working;
      o.shadow = true;
      o.ahead = book_.level_mask_qty(o.side, o.px, kMaskHist | kMaskAgent);
      shadow_working_.push_back(idx);
      publish_order(o, OrderEv::Accepted, Reject::None);
    } else {
      own_done(o, OwnStatus::Cancelled,
               o.filled == 0 && o.type == OrdType::Market ? Reject::NoLiquidity : Reject::None);
    }
    return;
  }
  const SubmitResult r = matcher_.submit(req, *this);
  if (r.reject != Reject::None) {
    own_done(o, OwnStatus::Rejected, r.reject);
    return;
  }
  if (o.status != OwnStatus::InFlight) return;
  if (r.rested > 0) {
    o.status = OwnStatus::Working;
    publish_order(o, OrderEv::Accepted, Reject::None);
  } else {
    own_done(o, OwnStatus::Cancelled,
             o.filled == 0 && o.type == OrdType::Market ? Reject::NoLiquidity : Reject::None);
  }
}

void Simulation::own_cancel_arrive(std::size_t idx) {
  OwnOrderState& o = own_[idx];
  if (o.status != OwnStatus::Working) return;  // already done (filled) - cancel is a no-op
  if (!o.shadow) book_.cancel(o.id);
  own_done(o, OwnStatus::Cancelled, Reject::None);
}

void Simulation::schedule_impact() {
  if (impact_scheduled_ || naive_ || cfg_.mode != 0 || !cfg_.impact.enabled || !feed_) return;
  impact_scheduled_ = true;
  kernel_.schedule(kernel_.now() + static_cast<Ts>(cfg_.impact.tick_ms * 1e6), comp_, kImpactTick);
}

void Simulation::impact_tick() {
  impact_scheduled_ = false;
  const double I = impact_.at(kernel_.now());
  const Px target = static_cast<Px>(std::llround(rho_ * I));
  const Px delta = target - feed_->shift();
  if (delta != 0) feed_->apply_shift(delta);
  ledger_.prune(kernel_.now());
  if (impact_.active()) schedule_impact();
}

// ---------------------------------------------------------------- matcher sink
void Simulation::on_fill(const Fill& f) {
  if (cfg_.record_prints && !(naive_ && f.taker_cls == OwnerClass::Hist))
    prints_.push_back(PrintRec{f.ts, f.px, f.qty, f.taker_side, f.taker_cls, f.maker_cls});
  bus_.trades.publish(TradeMsg{f});
  if (!(naive_ && f.taker_cls == OwnerClass::Hist) && f.taker_cls != OwnerClass::Own &&
      f.maker_cls != OwnerClass::Own) {
    public_volume_ += f.qty;
    public_notional_ += static_cast<double>(f.px) * static_cast<double>(f.qty);
  }
  if (f.maker_cls == OwnerClass::Own) {
    const auto i = own_index(f.maker_id);
    if (i < own_.size()) own_fill(own_[i], f.ts, f.px, f.qty, true, false, &f);
    if (f.taker_cls == OwnerClass::Hist) own_hist_fills_ += f.qty;
  }
  if (f.taker_cls == OwnerClass::Own) {
    const auto i = own_index(f.taker_id);
    if (i < own_.size()) own_fill(own_[i], f.ts, f.px, f.qty, false, false, &f);
    if (f.maker_cls == OwnerClass::Hist)
      ledger_.add(opposite(f.taker_side), f.px, rho_ * static_cast<double>(f.qty), f.ts);
  }
  if (f.maker_cls == OwnerClass::Agent && f.maker_owner >= kFirstAgentOwner) {
    const auto k = f.maker_owner - kFirstAgentOwner;
    if (k < agent_by_owner_.size()) agent_by_owner_[k]->on_fill(f, true);
  }
  if (f.taker_cls == OwnerClass::Agent && f.taker_owner >= kFirstAgentOwner) {
    const auto k = f.taker_owner - kFirstAgentOwner;
    if (k < agent_by_owner_.size()) agent_by_owner_[k]->on_fill(f, false);
  }
}

void Simulation::on_maker_removed(const OrderNode& n, Reject why) {
  if (n.cls == OwnerClass::Own) {
    const auto i = own_index(n.id);
    if (i < own_.size() && own_[i].status == OwnStatus::Working) own_done(own_[i], OwnStatus::Cancelled, why);
  } else if (n.cls == OwnerClass::Agent && n.owner >= kFirstAgentOwner) {
    const auto k = n.owner - kFirstAgentOwner;
    if (k < agent_by_owner_.size()) agent_by_owner_[k]->on_removed(n.id);
  }
}

void Simulation::note_hist_print(Ts ts, Px px, Qty qty, Side aggressor) {
  public_volume_ += qty;
  public_notional_ += static_cast<double>(px) * static_cast<double>(qty);
  if (cfg_.record_prints)
    prints_.push_back(PrintRec{ts, px, qty, aggressor, OwnerClass::Hist, OwnerClass::Hist});
}

// ---------------------------------------------------------------- agents
OrderId Simulation::agent_submit(OwnerId owner, Side side, OrdType type, Px px, Qty qty) {
  const OrderId id = (static_cast<OrderId>(owner) << 40) + (++agent_ids_);
  OrderRequest req{id, owner, OwnerClass::Agent, side, type, px, qty, kernel_.now()};
  const SubmitResult r = matcher_.submit(req, *this);
  bus_.agent_orders.publish(AgentOrderMsg{kernel_.now(), owner, id, side, type, px, qty, false});
  touch();
  return (r.reject == Reject::None && r.rested > 0) ? id : 0;
}

bool Simulation::agent_cancel(OwnerId owner, OrderId id) {
  const OrderNode* n = book_.find(id);
  if (!n || n->owner != owner) return false;
  bus_.agent_orders.publish(
      AgentOrderMsg{kernel_.now(), owner, id, n->side, OrdType::Limit, n->px, n->qty, true});
  book_.cancel(id);
  touch();
  return true;
}

// ---------------------------------------------------------------- shadow (rho = 0) queue model
bool Simulation::has_shadow_at(Side s, Px px) const {
  for (auto i : shadow_working_) {
    const auto& o = own_[i];
    if (o.status == OwnStatus::Working && o.side == s && o.px == px) return true;
  }
  return false;
}

std::uint32_t Simulation::first_own_at(Side s, Px px) const {
  const Level* l = book_.level(s, px);
  if (!l || l->cls_qty[static_cast<int>(OwnerClass::Own)] == 0) return kNil;
  for (auto i = l->head; i != kNil; i = book_.node(i).next)
    if (book_.node(i).cls == OwnerClass::Own) return i;
  return kNil;
}

void Simulation::shadow_on_trade(Side aggressor, Px px, Qty qty, Ts ts) {
  const Side ps = opposite(aggressor);
  Qty vol_left = qty;
  bool any_done = false;
  for (auto i : shadow_working_) {
    if (vol_left <= 0) break;
    OwnOrderState& o = own_[i];
    if (o.status != OwnStatus::Working || o.side != ps) continue;
    const Qty rem = o.qty - o.filled;
    Qty fill = 0;
    if (better(ps, o.px, px)) {
      fill = std::min(rem, vol_left);  // the aggressor traded through our price
    } else if (o.px == px) {
      const Qty avail = qty - o.ahead;
      fill = std::clamp<Qty>(avail, 0, std::min(rem, vol_left));
      o.ahead = std::max<Qty>(0, o.ahead - qty);
    }
    if (fill > 0) {
      own_fill(o, ts, o.px, fill, true, true, nullptr);
      vol_left -= fill;
      if (o.status != OwnStatus::Working) any_done = true;
    }
  }
  if (any_done || shadow_working_.size() > 512) {
    std::size_t j = 0;
    for (auto i : shadow_working_)
      if (own_[i].status == OwnStatus::Working) shadow_working_[j++] = i;
    shadow_working_.resize(j);
  }
}

void Simulation::shadow_on_decrease(Side s, Px px, Qty before, Qty delta) {
  for (auto i : shadow_working_) {
    OwnOrderState& o = own_[i];
    if (o.status != OwnStatus::Working || o.side != s || o.px != px) continue;
    const Qty a = std::min(o.ahead, before);
    const Qty b = before - a;
    const double sh =
        cancel_share_ahead(cfg_.queue, static_cast<double>(a), static_cast<double>(b), queue_rng_);
    Qty da = static_cast<Qty>(std::llround(static_cast<double>(delta) * sh));
    da = std::max(da, delta - b);
    da = std::min(da, std::min(a, delta));
    o.ahead = a - da;
  }
}

void Simulation::shadow_on_top() {
  for (auto i : shadow_working_) {
    OwnOrderState& o = own_[i];
    if (o.status != OwnStatus::Working) continue;
    const Side ms = opposite(o.side);
    const Px opp = book_.best(ms);
    if (opp != kNoPx && crosses(o.side, opp, o.px)) {
      // Marketable resting order (naive): take the displayed touch, invisibly.
      const Qty q = std::min(o.qty - o.filled, book_.level_qty(ms, opp));
      own_fill(o, kernel_.now(), opp, q, false, true, nullptr);
      continue;
    }
    const Qty lvl = book_.level_mask_qty(o.side, o.px, kMaskHist | kMaskAgent);
    if (o.ahead > lvl) o.ahead = lvl;
  }
}

}  // namespace mirage
