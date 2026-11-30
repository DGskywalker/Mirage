#include <catch2/catch_test_macros.hpp>

#include "mirage/book.hpp"
#include "mirage/rng.hpp"

using namespace mirage;

TEST_CASE("book add, best prices, L1/L2 views", "[book]") {
  Book b(10, 64);
  REQUIRE(b.add(1, Side::Buy, 1000, 5, 7, OwnerClass::Hist, 0));
  REQUIRE(b.add(2, Side::Buy, 999, 3, 7, OwnerClass::Agent, 0));
  REQUIRE(b.add(3, Side::Sell, 1002, 4, 8, OwnerClass::Own, 0));
  REQUIRE(b.add(4, Side::Sell, 1003, 6, 8, OwnerClass::Hist, 0));
  REQUIRE_FALSE(b.add(1, Side::Buy, 1000, 5, 7, OwnerClass::Hist, 0));  // duplicate
  REQUIRE_FALSE(b.add(9, Side::Buy, 1000, 0, 7, OwnerClass::Hist, 0));  // zero qty
  REQUIRE(b.best_bid() == 1000);
  REQUIRE(b.best_ask() == 1002);
  const L1 l1 = b.l1();
  REQUIRE(l1.bid_qty == 5);
  REQUIRE(l1.ask_qty == 4);
  const L1 ex = b.l1_masked(kMaskHist | kMaskAgent);  // excluding own
  REQUIRE(ex.ask == 1003);
  REQUIRE(ex.ask_qty == 6);
  Px px[4];
  Qty q[4];
  REQUIRE(b.depth(Side::Buy, 4, px, q) == 2);
  REQUIRE(px[1] == 999);
  REQUIRE(q[1] == 3);
  REQUIRE(b.side_total(Side::Sell, kMaskAll) == 10);
  REQUIRE(b.check_invariants().empty());
}

TEST_CASE("book cancel/reduce keep aggregates and best prices consistent", "[book]") {
  Book b(10, 64);
  for (OrderId i = 1; i <= 5; ++i) REQUIRE(b.add(i, Side::Buy, 1000, 10, 1, OwnerClass::Hist, 0));
  REQUIRE(b.add(6, Side::Buy, 998, 10, 1, OwnerClass::Hist, 0));
  REQUIRE(b.queue_ahead(4) == 30);
  REQUIRE(b.reduce(2, 4) == 6);
  REQUIRE(b.queue_ahead(4) == 26);
  REQUIRE(b.cancel(1));
  REQUIRE_FALSE(b.cancel(1));
  REQUIRE(b.queue_ahead(4) == 16);
  for (OrderId i = 2; i <= 5; ++i) REQUIRE(b.cancel(i));
  REQUIRE(b.best_bid() == 998);
  REQUIRE(b.reduce(6, 100) == 0);
  REQUIRE_FALSE(b.has_bid());
  REQUIRE(b.order_count() == 0);
  REQUIRE(b.check_invariants().empty());
}

TEST_CASE("book recentres when prices leave the window", "[book]") {
  Book b(8, 64);  // 256 levels
  REQUIRE(b.add(1, Side::Buy, 10000, 1, 1, OwnerClass::Hist, 0));
  REQUIRE(b.add(2, Side::Sell, 10100, 1, 1, OwnerClass::Hist, 0));
  REQUIRE(b.add(3, Side::Sell, 10200, 1, 1, OwnerClass::Hist, 0));  // forces recentre
  REQUIRE(b.stats().recentres >= 1);
  REQUIRE(b.best_bid() == 10000);
  REQUIRE(b.best_ask() == 10100);
  REQUIRE(b.next_worse(Side::Sell, 10100) == 10200);
  REQUIRE_FALSE(b.add(4, Side::Sell, 10400, 1, 1, OwnerClass::Hist, 0));  // span too wide
  REQUIRE(b.check_invariants().empty());
}

TEST_CASE("best_excluding_owner skips a participant's own quotes", "[book]") {
  Book b(10, 64);
  REQUIRE(b.add(1, Side::Sell, 1001, 5, 9, OwnerClass::Agent, 0));
  REQUIRE(b.add(2, Side::Sell, 1002, 7, 3, OwnerClass::Hist, 0));
  Qty q = 0;
  REQUIRE(b.best_excluding_owner(Side::Sell, 9, &q) == 1002);
  REQUIRE(q == 7);
  REQUIRE(b.best_excluding_owner(Side::Sell, 3, &q) == 1001);
}

TEST_CASE("id map survives heavy churn with tombstones", "[book]") {
  IdMap m(16);
  Pcg64 r(1, 2);
  std::vector<OrderId> live;
  for (int i = 0; i < 20000; ++i) {
    if (live.empty() || r.uniform() < 0.6) {
      const OrderId k = 1 + r.below(1ull << 40);
      if (m.insert(k, static_cast<std::uint32_t>(i))) live.push_back(k);
    } else {
      const auto j = r.below(live.size());
      REQUIRE(m.erase(live[j]));
      live[j] = live.back();
      live.pop_back();
    }
  }
  REQUIRE(m.size() == live.size());
  for (auto k : live) REQUIRE(m.find(k) != kNil);
}

TEST_CASE("collect_class returns class orders best to worst", "[book]") {
  Book b(10, 64);
  REQUIRE(b.add(1, Side::Buy, 999, 1, 0, OwnerClass::Hist, 0));
  REQUIRE(b.add(2, Side::Buy, 1000, 1, 0, OwnerClass::Hist, 0));
  REQUIRE(b.add(3, Side::Buy, 1000, 1, 1, OwnerClass::Own, 0));
  REQUIRE(b.add(4, Side::Sell, 1001, 1, 0, OwnerClass::Hist, 0));
  std::vector<OrderId> v;
  b.collect_class(OwnerClass::Hist, v);
  REQUIRE(v == std::vector<OrderId>{2, 1, 4});
}
