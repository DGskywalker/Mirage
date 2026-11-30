#include <catch2/catch_test_macros.hpp>
#include <set>
#include <vector>

#include "mirage/bus.hpp"
#include "mirage/kernel.hpp"
#include "mirage/rng.hpp"

using namespace mirage;

namespace {
struct Rec : Component {
  std::vector<std::pair<Ts, std::int64_t>> seen;
  void on_event(const Event& e) override { seen.emplace_back(e.ts, e.a); }
};
struct Chain : Component {
  Kernel* k = nullptr;
  std::uint32_t self = 0;
  int left = 0;
  std::vector<Ts> seen;
  void on_event(const Event& e) override {
    seen.push_back(e.ts);
    if (--left > 0) k->schedule(e.ts + 5, self, 0);
  }
};
}  // namespace

TEST_CASE("kernel orders by timestamp then by scheduling sequence", "[kernel]") {
  Kernel k;
  Rec r;
  const auto id = k.add_component(&r);
  k.schedule(30, id, 0, 1);
  k.schedule(10, id, 0, 2);
  k.schedule(10, id, 0, 3);  // same ts: scheduled later -> processed later
  k.schedule(20, id, 0, 4);
  k.schedule(10, id, 0, 5);
  while (k.step()) {
  }
  std::vector<std::int64_t> order;
  for (auto& [t, a] : r.seen) order.push_back(a);
  REQUIRE(order == std::vector<std::int64_t>{2, 3, 5, 4, 1});
  REQUIRE(k.now() == 30);
  REQUIRE(k.processed() == 5);
}

TEST_CASE("kernel clamps past events to now and run_until advances the clock", "[kernel]") {
  Kernel k;
  Chain c;
  c.k = &k;
  c.self = k.add_component(&c);
  c.left = 4;
  k.schedule(100, c.self, 0);
  k.run_until(112);
  REQUIRE(c.seen == std::vector<Ts>{100, 105, 110});
  REQUIRE(k.now() == 112);
  k.schedule(50, c.self, 0);  // in the past -> clamped
  REQUIRE(k.next_ts() == 112);
  k.run_until(1000);
  REQUIRE(k.empty());
}

TEST_CASE("kernel steady-state scheduling does not grow the heap", "[kernel]") {
  Kernel k(1024);
  Chain c;
  c.k = &k;
  c.self = k.add_component(&c);
  c.left = 100000;
  k.schedule(0, c.self, 0);
  const auto cap = k.heap_capacity();
  k.run_until(1'000'000'000);
  REQUIRE(k.heap_capacity() == cap);
  REQUIRE(c.seen.size() == 100000);
}

TEST_CASE("PCG64 streams are reproducible and independent", "[rng]") {
  auto a = derive_rng(7, "agent/0");
  auto b = derive_rng(7, "agent/0");
  auto c = derive_rng(7, "agent/1");
  auto d = derive_rng(8, "agent/0");
  bool all_eq = true, any_eq_c = false, any_eq_d = false;
  for (int i = 0; i < 1000; ++i) {
    const auto x = a.next(), y = b.next(), z = c.next(), w = d.next();
    all_eq &= x == y;
    any_eq_c |= x == z;
    any_eq_d |= x == w;
  }
  REQUIRE(all_eq);
  REQUIRE_FALSE(any_eq_c);
  REQUIRE_FALSE(any_eq_d);
}

TEST_CASE("RNG distributions have the right moments", "[rng]") {
  Pcg64 r(123, 456);
  const int n = 200000;
  double su = 0, se = 0, sn = 0, sn2 = 0, sg = 0;
  std::set<std::uint64_t> below;
  for (int i = 0; i < n; ++i) {
    const double u = r.uniform();
    REQUIRE(u >= 0.0);
    REQUIRE(u < 1.0);
    su += u;
    se += r.exponential(2.0);
    const double z = r.normal();
    sn += z;
    sn2 += z * z;
    sg += static_cast<double>(r.geometric(0.25));
    below.insert(r.below(7));
  }
  REQUIRE(std::abs(su / n - 0.5) < 0.01);
  REQUIRE(std::abs(se / n - 0.5) < 0.01);
  REQUIRE(std::abs(sn / n) < 0.01);
  REQUIRE(std::abs(sn2 / n - 1.0) < 0.02);
  REQUIRE(std::abs(sg / n - 3.0) < 0.05);  // (1-p)/p
  REQUIRE(below.size() == 7);
  REQUIRE(*below.rbegin() == 6);
}

namespace {
struct Sub {
  int n = 0;
  Qty last = 0;
  void on(const TradeMsg& m) {
    ++n;
    last = m.fill.qty;
  }
};
}  // namespace

TEST_CASE("bus delivers to subscribers in registration order", "[bus]") {
  Topic<TradeMsg, 2> t;
  Sub a, b, c;
  REQUIRE(t.subscribe<Sub, &Sub::on>(&a));
  REQUIRE(t.subscribe<Sub, &Sub::on>(&b));
  REQUIRE_FALSE(t.subscribe<Sub, &Sub::on>(&c));  // capacity
  TradeMsg m{};
  m.fill.qty = 9;
  t.publish(m);
  REQUIRE(a.n == 1);
  REQUIRE(b.n == 1);
  REQUIRE(c.n == 0);
  REQUIRE(b.last == 9);
  REQUIRE(t.subscribers() == 2);
}
