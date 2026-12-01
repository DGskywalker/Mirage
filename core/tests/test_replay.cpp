#include <catch2/catch_test_macros.hpp>

#include "helpers.hpp"
#include "mirage/simulation.hpp"

using namespace mirage;
using namespace mirage::test;

namespace {
constexpr Ts T0 = 1'000'000'000'000;

struct Built {
  HistData h;
  Ts t = T0;
  void ev(Ts dt, int kind, Side s, Px px, Qty q, std::int64_t aux = 0) {
    t += dt;
    h.ts.push_back(t);
    h.kind.push_back(static_cast<std::uint8_t>(kind));
    h.side.push_back(static_cast<std::uint8_t>(s));
    h.px.push_back(px);
    h.qty.push_back(q);
    h.aux.push_back(aux);
  }
};

// Run a strategy that alternates passive and aggressive child orders.
void drive(Simulation& sim, int steps, Ts dt) {
  Ts t = sim.now();
  for (int i = 0; i < steps; ++i) {
    t += dt;
    sim.run_until(t);
    const L1 l = sim.strategy_l1();
    if (!l.valid()) continue;
    if (i % 3 == 0) sim.submit(Side::Buy, OrdType::IOC, l.ask + 2, 300);
    if (i % 3 == 1) {
      const OrderId id = sim.submit(Side::Buy, OrdType::Limit, l.bid, 200);
      if (i % 2) sim.cancel(id);
    }
  }
  sim.run_until(t + 60'000'000'000);
}

std::pair<std::string, std::string> run(double rho, std::uint64_t seed, bool strategy,
                                        std::uint64_t data_seed = 5) {
  SimConfig c = base_config(rho, seed);
  Simulation sim(c);
  sim.load_history(synthetic_history(data_seed, 3000));
  sim.start(T0);
  if (strategy) {
    drive(sim, 200, 50'000'000);
  } else {
    sim.run_until(T0 + Ts{200} * 50'000'000 + 60'000'000'000);
  }
  REQUIRE(sim.book().check_invariants().empty());
  return {sim.market_hash(), sim.full_hash()};
}
}  // namespace

TEST_CASE("pure replay is deterministic", "[replay][determinism]") {
  const auto a = run(0.0, 1, false);
  const auto b = run(0.0, 1, false);
  REQUIRE(a == b);
  const auto other_data = run(0.0, 1, false, 6);
  REQUIRE(other_data.first != a.first);
}

TEST_CASE("rho = 0 with a strategy reproduces the pure historical replay market log", "[replay][rho0]") {
  const auto pure = run(0.0, 1, false);
  const auto with_strategy = run(0.0, 99, true);
  REQUIRE(with_strategy.first == pure.first);    // market log identical
  REQUIRE(with_strategy.second != pure.second);  // but the full log contains our activity
}

TEST_CASE("rho = 0 creates no agents even when configured", "[replay][rho0]") {
  SimConfig c = base_config(0.0);
  Simulation sim(c);
  REQUIRE(sim.agent_count() == 0);
  SimConfig c1 = base_config(1.0);
  Simulation sim1(c1);
  REQUIRE(sim1.agent_count() == 4);
}

TEST_CASE("reactive replay differs from history and is seed-deterministic", "[replay][determinism]") {
  const auto pure = run(0.0, 1, false);
  const auto r1 = run(1.0, 7, true);
  const auto r1b = run(1.0, 7, true);
  const auto r2 = run(1.0, 8, true);
  REQUIRE(r1.first != pure.first);
  REQUIRE(r1 == r1b);
  REQUIRE(r1.second != r2.second);
  const auto half = run(0.5, 7, true);
  REQUIRE(half.first != r1.first);
}

TEST_CASE("queue position: passive fills need the queue ahead to trade first", "[replay][queue]") {
  for (double rho : {0.0, 1.0}) {
    Built b;
    b.ev(0, 0, Side::Buy, 100, 10);
    b.ev(0, 0, Side::Sell, 101, 10);
    b.ev(1'000'000'000, 1, Side::Sell, 100, 6);   // t0+1s: 6 of the 10 ahead trade
    b.ev(1'000'000'000, 1, Side::Sell, 100, 5);   // t0+2s: 4 ahead + 1 of ours
    b.ev(1'000'000'000, 1, Side::Sell, 100, 50);  // remainder of ours
    SimConfig c;
    c.rho = rho;
    c.mm.count = c.mom.count = c.noise.count = 0;
    c.latency.model = 0;
    c.latency.submit_us = 1000;
    c.impact.enabled = false;
    Simulation sim(c);
    sim.load_history(b.h);
    sim.start(T0);
    sim.run_until(T0 + 100'000'000);
    const OrderId id = sim.submit(Side::Buy, OrdType::Limit, 100, 3);
    sim.run_until(T0 + 200'000'000);
    REQUIRE(sim.queue_ahead(id) == 10);
    sim.run_until(T0 + 1'500'000'000);
    REQUIRE(sim.order(id)->filled == 0);
    REQUIRE(sim.queue_ahead(id) == 4);
    sim.run_until(T0 + 2'500'000'000);
    REQUIRE(sim.order(id)->filled == 1);
    sim.run_until(T0 + 3'500'000'000);
    REQUIRE(sim.order(id)->filled == 3);
    REQUIRE(sim.order(id)->status == OwnStatus::Filled);
    REQUIRE(sim.position() == 3);
  }
}

TEST_CASE("queue position: pro-rata cancel allocation", "[replay][queue]") {
  for (double rho : {0.0, 1.0}) {
    Built b;
    b.ev(0, 0, Side::Buy, 100, 10);
    b.ev(0, 0, Side::Sell, 101, 10);
    b.ev(1'000'000'000, 0, Side::Buy, 100, 20);  // 10 more join behind us
    b.ev(1'000'000'000, 0, Side::Buy, 100, 10);  // 10 cancelled: pro-rata -> 5 from ahead
    SimConfig c;
    c.rho = rho;
    c.mm.count = c.mom.count = c.noise.count = 0;
    c.latency.model = 0;
    c.impact.enabled = false;
    c.queue.model = 0;
    Simulation sim(c);
    sim.load_history(b.h);
    sim.start(T0);
    sim.run_until(T0 + 100'000'000);
    const OrderId id = sim.submit(Side::Buy, OrdType::Limit, 100, 3);
    sim.run_until(T0 + 1'500'000'000);
    REQUIRE(sim.queue_ahead(id) == 10);
    sim.run_until(T0 + 2'500'000'000);
    REQUIRE(sim.queue_ahead(id) == 5);
  }
}

TEST_CASE("invisible (rho = 0) taking leaves the book untouched; reactive taking depletes it", "[replay]") {
  for (double rho : {0.0, 1.0}) {
    Built b;
    b.ev(0, 0, Side::Buy, 100, 10);
    b.ev(0, 0, Side::Sell, 101, 10);
    b.ev(2'000'000'000, 0, Side::Sell, 101, 10);  // history re-asserts the ask size
    SimConfig c;
    c.rho = rho;
    c.mm.count = c.mom.count = c.noise.count = 0;
    c.latency.model = 0;
    c.impact.enabled = false;
    c.react.resilience_s = 1000.0;
    Simulation sim(c);
    sim.load_history(b.h);
    sim.start(T0);
    sim.run_until(T0 + 100'000'000);
    sim.submit(Side::Buy, OrdType::IOC, 101, 6);
    sim.run_until(T0 + 1'000'000'000);
    REQUIRE(sim.position() == 6);
    REQUIRE(sim.market_l1().ask_qty == (rho == 0.0 ? 10 : 4));
    sim.run_until(T0 + 3'000'000'000);
    // naive: history refills the level; reactive: the depletion ledger persists
    REQUIRE(sim.market_l1().ask_qty == (rho == 0.0 ? 10 : 4));
  }
}

TEST_CASE("risk engine rejects with reason codes", "[risk]") {
  SimConfig c;
  c.risk.max_order_qty = 100;
  c.risk.max_position = 150;
  c.risk.price_band_bps = 50;
  c.risk.max_msgs = 3;
  c.risk.msg_window_s = 10;
  c.mm.count = c.mom.count = c.noise.count = 0;
  Simulation sim(c);
  Built b;
  b.ev(0, 0, Side::Buy, 100000, 10);
  b.ev(0, 0, Side::Sell, 100001, 10);
  sim.load_history(b.h);
  sim.start(T0);
  sim.run_until(T0 + 1000);
  REQUIRE(sim.order(sim.submit(Side::Buy, OrdType::Limit, 100000, 101))->reason == Reject::RiskMaxQty);
  REQUIRE(sim.order(sim.submit(Side::Buy, OrdType::Limit, 90000, 10))->reason == Reject::RiskPriceBand);
  REQUIRE(sim.order(sim.submit(Side::Buy, OrdType::Limit, 100000, 100))->status == OwnStatus::InFlight);
  REQUIRE(sim.order(sim.submit(Side::Buy, OrdType::Limit, 100000, 60))->reason == Reject::RiskPosition);
  REQUIRE(sim.order(sim.submit(Side::Sell, OrdType::Limit, 100010, 10))->status == OwnStatus::InFlight);
  REQUIRE(sim.order(sim.submit(Side::Sell, OrdType::Limit, 100010, 10))->status == OwnStatus::InFlight);
  REQUIRE(sim.order(sim.submit(Side::Sell, OrdType::Limit, 100010, 10))->reason == Reject::RiskThrottle);
  sim.risk_mut().kill();
  REQUIRE(sim.order(sim.submit(Side::Sell, OrdType::Limit, 100010, 1))->reason == Reject::RiskKillSwitch);
  REQUIRE(sim.risk().total_rejects() == 5);
}

TEST_CASE("synthetic mode: agents alone generate a two-sided market", "[agents]") {
  SimConfig c;
  c.mode = 1;
  c.synthetic_mid = 700000;
  c.mm.count = 2;
  c.mom.count = 1;
  c.noise.count = 2;
  Simulation sim(c);
  sim.start(T0);
  sim.run_until(T0 + 120'000'000'000);
  REQUIRE(sim.market_l1().valid());
  REQUIRE(sim.prints().size() > 50);
  REQUIRE(sim.book().check_invariants().empty());
  std::size_t n_mm = 0;
  for (std::size_t i = 0; i < sim.agent_count(); ++i) n_mm += sim.agent_inventory(i) != 0;
  REQUIRE(n_mm > 0);
}

TEST_CASE("impact shifts the replayed book in the direction of our trades", "[replay][impact]") {
  SimConfig c = base_config(1.0, 3);
  c.mm.count = c.mom.count = c.noise.count = 0;
  c.impact.g0_ticks = 4.0;
  c.impact.beta = 0.2;
  Simulation sim(c);
  sim.load_history(synthetic_history(11, 4000));
  sim.start(T0);
  Ts t = T0;
  for (int i = 0; i < 40; ++i) {
    t += 100'000'000;
    sim.run_until(t);
    const L1 l = sim.strategy_l1();
    if (l.valid()) sim.submit(Side::Buy, OrdType::IOC, l.ask + 3, 400);
  }
  sim.run_until(t + 200'000'000);
  REQUIRE(sim.impact_shift() > 0);
  REQUIRE(sim.book().check_invariants().empty());
}
