#pragma once
// The simulation: kernel + bus + book + matcher + replay + agents + models + risk +
// recorder, wired together. See docs/design/06_reactive_replay.md.
#include <memory>
#include <string>
#include <vector>

#include "mirage/bus.hpp"
#include "mirage/kernel.hpp"
#include "mirage/matching.hpp"
#include "mirage/models.hpp"
#include "mirage/recorder.hpp"
#include "mirage/risk.hpp"
#include "mirage/rng.hpp"

namespace mirage {

struct ReactConfig {
  double resilience_s = 5.0;  // depletion ledger decay time
  double p_reroute = 0.5;     // conditional on reacting
  double p_delay = 0.3;
  double p_cancel = 0.2;
  int reroute_ticks = 5;
  double delay_mean_ms = 200.0;
};

struct MarketMakerConfig {
  int count = 0;
  double gamma = 0.1;           // risk aversion (per lot-normalised inventory)
  double sigma_ticks = 3.0;     // volatility, ticks per sqrt(second)
  double horizon_s = 10.0;      // A-S horizon tau
  double k = 1.5;               // order-arrival decay per tick
  Qty quote_lots = 2000;        // base quote size (scaled by rho in hybrid mode)
  double refresh_ms = 250.0;
  Qty max_inventory_lots = 50000;
  double inventory_unit_lots = 2000;  // inventory normalisation for the skew
  double tox_horizon_ms = 1000.0;
  double tox_sensitivity = 0.5;  // spread multiplier per tick of adverse markout
  double tox_decay = 0.1;        // EWMA weight of a new markout
  double min_half_spread_ticks = 0.5;
};

struct MomentumConfig {
  int count = 0;
  double mu = 0.02;       // baseline intensity (1/s)
  double alpha = 0.3;     // excitation per qualifying mid move (branching contribution)
  double beta = 1.0;      // decay (1/s)
  double lookback_s = 5.0;
  double size_mu = 4.5;   // lognormal size (lots)
  double size_sigma = 1.2;
  int max_slip_ticks = 5;
  double move_threshold_ticks = 1.0;
};

struct NoiseConfig {
  int count = 0;
  double market_rate = 0.5;  // per second (scaled by rho in hybrid mode)
  double limit_rate = 3.0;
  double cancel_rate = 2.5;
  double size_mu = 3.5;
  double size_sigma = 1.5;
  double depth_p = 0.35;     // geometric distance-from-touch parameter
  int max_resting = 400;
  int max_slip_ticks = 3;
};

struct SimConfig {
  std::uint64_t seed = 1;
  double rho = 0.0;
  int mode = 0;  // 0 = hybrid (replay + agents), 1 = synthetic (agents only)
  InstrumentSpec inst;
  Stp stp = Stp::CancelTaker;
  LatencyConfig latency;
  FeeConfig fees;
  ImpactConfig impact;
  QueueConfig queue;
  ReactConfig react;
  RiskConfig risk;
  MarketMakerConfig mm;
  MomentumConfig mom;
  NoiseConfig noise;
  Px synthetic_mid = 0;  // initial mid (ticks) for synthetic mode
  // Synthetic mode only: latent fundamental price that market makers quote around
  // (jump-diffusion; total variance sigma^2 per second, a share of it from jumps).
  double fundamental_sigma_ticks = 0.0;  // 0 = off (makers centre on the book)
  double fundamental_jump_share = 0.0;   // share of variance from jumps
  double fundamental_jump_rate = 0.05;   // jumps per second
  bool record_mids = true;
  bool record_prints = true;
  unsigned book_log2 = 17;
};

enum class OwnStatus : std::uint8_t { InFlight = 0, Working = 1, Filled = 2, Cancelled = 3, Rejected = 4 };

struct OwnOrderState {
  OrderId id = 0;
  Side side = Side::Buy;
  OrdType type = OrdType::Limit;
  Px px = 0;
  Qty qty = 0;
  Qty filled = 0;
  OwnStatus status = OwnStatus::InFlight;
  Reject reason = Reject::None;
  Ts submit_ts = 0;
  Ts arrive_ts = 0;
  Ts done_ts = 0;
  double notional = 0.0;  // sum px*qty (ticks*lots) of fills
  // shadow (rho = 0) queue tracking
  bool shadow = false;
  Qty ahead = 0;
  bool cancel_requested = false;
};

struct OwnFillRec {
  Ts ts;
  OrderId id;
  Side side;
  Px px;
  Qty qty;
  bool maker;
  bool invisible;
  double fee;
};

struct PrintRec {
  Ts ts;
  Px px;
  Qty qty;
  Side aggressor;
  OwnerClass taker_cls;
  OwnerClass maker_cls;
};

struct MidRec {
  Ts ts;
  std::int64_t mid2;
  Px bid;
  Px ask;
  Qty bid_qty;
  Qty ask_qty;
};

// Historical event stream (normalised schema, see python/mirage/data/normalise.py).
struct HistData {
  std::vector<Ts> ts;
  std::vector<std::uint8_t> kind;  // HistKind: 0 top (BookDelta at touch), 1 trade, 2 snapshot
  std::vector<std::uint8_t> side;  // top: book side; trade: aggressor side
  std::vector<Px> px;
  std::vector<Qty> qty;  // snapshot: number of level rows
  std::vector<std::int64_t> aux;  // snapshot: offset into snap_* arrays
  std::vector<std::uint8_t> snap_side;
  std::vector<Px> snap_px;
  std::vector<Qty> snap_qty;
};

class Simulation;

class Agent : public Component {
 public:
  Agent(Simulation& sim, OwnerId owner) : sim_(sim), owner_(owner) {}
  virtual void start(Ts t0) = 0;
  virtual void on_fill(const Fill& f, bool maker) = 0;
  virtual void on_removed(OrderId) {}
  virtual void on_top(const TopMsg&) {}
  virtual Qty inventory() const { return 0; }
  virtual const char* kind() const = 0;
  OwnerId owner() const { return owner_; }
  std::uint32_t comp() const { return comp_; }
  void set_comp(std::uint32_t c) { comp_ = c; }

 protected:
  Simulation& sim_;
  OwnerId owner_;
  std::uint32_t comp_ = 0;
};

class HistoricalFeed : public Component {
 public:
  enum Kind : std::uint32_t { kNext = 1, kDelayed = 2 };
  HistoricalFeed(Simulation& sim, Pcg64 rng);
  void start();
  void on_event(const Event& ev) override;
  void apply_shift(Px delta);
  Px shift() const { return shift_; }
  std::size_t cursor() const { return cursor_; }
  std::uint64_t rerouted() const { return rerouted_; }
  std::uint64_t delayed() const { return delayed_; }
  std::uint64_t cancelled() const { return cancelled_; }
  std::uint64_t dropped() const { return dropped_; }
  Qty dropped_qty() const { return dropped_qty_; }

 private:
  void apply(std::size_t i);
  void on_top(Ts ts, Side s, Px p, Qty q);
  void on_trade(Ts ts, Side aggressor, Px p, Qty q, bool delayed_retry);
  void on_snapshot(Ts ts, std::size_t off, std::size_t n);
  void set_level(Side s, Px px, Qty target);
  void add_hist(Side s, Px px, Qty q);
  void reduce_hist(Side s, Px px, Qty d);
  void clear_through(Side s, Px px);  // remove HIST strictly better than px on side s
  void clear_hist_level(Side s, Px px);
  Qty target_for(Side s, Px px, Qty q, Ts ts) const;
  OrderId next_id() { return (1ull << 61) + (++ids_); }

  Simulation& sim_;
  Pcg64 rng_;
  std::size_t cursor_ = 0;
  Px shift_ = 0;
  std::uint64_t ids_ = 0;
  struct Delayed {
    Side side;
    Px px;  // unshifted
    Qty qty;
  };
  std::vector<Delayed> delayed_q_;
  std::uint64_t rerouted_ = 0, delayed_ = 0, cancelled_ = 0, dropped_ = 0;
  Qty dropped_qty_ = 0;
  std::vector<OrderId> scratch_;
};

class Simulation : public Component {
 public:
  enum Kind : std::uint32_t { kOwnArrive = 1, kOwnCancel = 2, kImpactTick = 3 };

  explicit Simulation(const SimConfig& cfg);
  ~Simulation() override;

  // --- setup
  void load_history(HistData data);
  void start(Ts t0);

  // --- driving
  void run_until(Ts t);
  bool step() { return kernel_.step(); }
  Ts now() const { return kernel_.now(); }

  // --- strategy gateway
  OrderId submit(Side side, OrdType type, Px px, Qty qty);
  bool cancel(OrderId id);
  const OwnOrderState* order(OrderId id) const;
  std::vector<OwnFillRec> drain_fills();
  L1 strategy_l1() const;  // delayed by market-data latency
  L1 market_l1() const { return book_.l1_masked(kMaskHist | kMaskAgent); }
  Qty position() const { return position_; }
  double cash() const { return cash_; }
  double fees_paid() const { return fees_; }
  Qty open_qty(Side s) const;
  Qty queue_ahead(OrderId id) const;

  // --- services for agents and the feed
  Book& book() { return book_; }
  const Book& book() const { return book_; }
  Matcher& matcher() { return matcher_; }
  Kernel& kernel() { return kernel_; }
  Bus& bus() { return bus_; }
  const SimConfig& config() const { return cfg_; }
  const HistData& hist() const { return hist_; }
  double rho() const { return rho_; }
  bool naive() const { return naive_; }
  double agent_scale() const { return cfg_.mode == 1 ? 1.0 : rho_; }
  std::uint32_t comp_id() const { return comp_; }
  std::uint32_t feed_comp() const { return feed_comp_; }
  HistoricalFeed* feed() { return feed_.get(); }
  DepletionLedger& ledger() { return ledger_; }
  Pcg64 make_rng(const std::string& label) const { return derive_rng(cfg_.seed, label); }
  OrderId agent_submit(OwnerId owner, Side side, OrdType type, Px px, Qty qty);
  bool agent_cancel(OwnerId owner, OrderId id);
  void touch();  // re-evaluate L1, publish TopMsg if it changed
  // Matcher sink
  void on_fill(const Fill& f);
  void on_maker_removed(const OrderNode& n, Reject why);
  // hooks from the feed for shadow (rho = 0) own orders
  void shadow_on_trade(Side aggressor, Px px, Qty qty, Ts ts);
  void shadow_on_decrease(Side s, Px px, Qty before, Qty delta);
  void shadow_on_top();
  bool has_shadow_at(Side s, Px px) const;
  // own resting orders at a level (real book) -> first own node index, kNil if none
  std::uint32_t first_own_at(Side s, Px px) const;
  void note_hist_print(Ts ts, Px px, Qty qty, Side aggressor);
  Pcg64& queue_rng() { return queue_rng_; }
  Qty own_hist_fills() const { return own_hist_fills_; }
  // mid (half ticks) of the market excluding own orders; falls back to the last valid mid,
  // then to the configured synthetic mid.
  std::int64_t ref_mid2() const;
  // Latent fundamental (ticks) at time t; NaN when disabled. Advanced lazily, monotone in t.
  double fundamental(Ts t);

  // --- analytics
  const std::vector<PrintRec>& prints() const { return prints_; }
  // cumulative public traded volume (lots) and notional (ticks*lots), excluding our own fills
  Qty public_volume() const { return public_volume_; }
  double public_notional() const { return public_notional_; }
  const std::vector<MidRec>& mids() const { return mids_; }
  std::string full_hash() { return recorder_.full_hash(); }
  std::string market_hash() { return recorder_.market_hash(); }
  std::uint64_t events_processed() const { return kernel_.processed(); }
  std::uint64_t full_records() const { return recorder_.full_records(); }
  std::uint64_t market_records() const { return recorder_.market_records(); }
  const RiskEngine& risk() const { return risk_; }
  RiskEngine& risk_mut() { return risk_; }
  Px impact_shift() const { return feed_ ? feed_->shift() : 0; }
  double impact_now() { return impact_.at(kernel_.now()); }
  std::size_t agent_count() const { return agents_.size(); }
  Qty agent_inventory(std::size_t i) const;
  const std::vector<OwnOrderState>& own_orders() const { return own_; }

  void on_event(const Event& ev) override;

 private:
  void own_arrive(std::size_t idx);
  void own_cancel_arrive(std::size_t idx);
  void impact_tick();
  void own_fill(OwnOrderState& o, Ts ts, Px px, Qty q, bool maker, bool invisible, const Fill* f);
  void own_done(OwnOrderState& o, OwnStatus st, Reject why);
  void publish_order(const OwnOrderState& o, OrderEv ev, Reject why);
  std::size_t own_index(OrderId id) const;
  Ts channel_time(Ts lat);
  void schedule_impact();

  SimConfig cfg_;
  double rho_;
  bool naive_;
  Kernel kernel_;
  Bus bus_;
  Book book_;
  Matcher matcher_;
  Recorder recorder_;
  LatencyModel latency_;
  FeeModel fees_model_;
  PropagatorImpact impact_;
  DepletionLedger ledger_;
  RiskEngine risk_;
  Pcg64 queue_rng_;
  Pcg64 fund_rng_;
  double fund_ = 0.0;
  Ts fund_t_ = 0;
  Ts fund_next_jump_ = 0;
  bool fund_init_ = false;
  HistData hist_;
  std::unique_ptr<HistoricalFeed> feed_;
  std::vector<std::unique_ptr<Agent>> agents_;
  std::vector<Agent*> agent_by_owner_;  // index owner - kFirstAgentOwner
  std::uint32_t comp_ = 0;
  std::uint32_t feed_comp_ = 0;

  std::vector<OwnOrderState> own_;
  std::vector<std::size_t> shadow_working_;
  std::vector<OwnFillRec> fills_;
  Qty position_ = 0;
  double cash_ = 0.0;
  double fees_ = 0.0;
  Ts last_channel_ = 0;
  bool impact_scheduled_ = false;
  bool started_ = false;
  OrderId agent_ids_ = 0;
  Qty own_hist_fills_ = 0;
  Qty public_volume_ = 0;
  double public_notional_ = 0.0;
  std::int64_t last_valid_mid2_ = 0;
  std::vector<std::size_t> scratch_idx_;

  L1 last_top_;
  std::vector<std::pair<Ts, L1>> md_ring_;
  std::size_t md_head_ = 0;
  std::size_t md_count_ = 0;
  std::vector<PrintRec> prints_;
  std::vector<MidRec> mids_;
};

}  // namespace mirage
