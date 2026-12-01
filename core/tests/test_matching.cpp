#include <catch2/catch_test_macros.hpp>

#include "helpers.hpp"
#include "mirage/matching.hpp"

using namespace mirage;
using mirage::test::NullSink;

namespace {
OrderRequest req(OrderId id, OwnerId owner, Side s, OrdType t, Px px, Qty q) {
  return OrderRequest{id, owner, OwnerClass::Agent, s, t, px, q, 0};
}
void seed_asks(Book& b) {
  b.add(100, Side::Sell, 1001, 5, 50, OwnerClass::Hist, 0);
  b.add(101, Side::Sell, 1001, 5, 51, OwnerClass::Hist, 0);
  b.add(102, Side::Sell, 1002, 10, 52, OwnerClass::Hist, 0);
  b.add(103, Side::Buy, 999, 10, 53, OwnerClass::Hist, 0);
}
}  // namespace

TEST_CASE("limit order matches price-time and rests the remainder", "[matching]") {
  Book b(10, 64);
  seed_asks(b);
  Matcher m(b, InstrumentSpec{}, Stp::CancelTaker);
  NullSink s;
  const auto r = m.submit(req(1, 7, Side::Buy, OrdType::Limit, 1002, 18), s);
  REQUIRE(r.reject == Reject::None);
  REQUIRE(r.filled == 18);
  REQUIRE(s.fills.size() == 3);
  REQUIRE(s.fills[0].maker_id == 100);  // FIFO within 1001
  REQUIRE(s.fills[1].maker_id == 101);
  REQUIRE(s.fills[2].px == 1002);
  REQUIRE(s.fills[2].maker_remaining == 2);
  const auto r2 = m.submit(req(2, 7, Side::Buy, OrdType::Limit, 1002, 5), s);
  REQUIRE(r2.filled == 2);
  REQUIRE(r2.rested == 3);
  REQUIRE(b.best_bid() == 1002);
  REQUIRE_FALSE(b.has_ask());
  REQUIRE(b.check_invariants().empty());
}

TEST_CASE("market, IOC, FOK and post-only semantics", "[matching]") {
  Book b(10, 64);
  seed_asks(b);
  Matcher m(b, InstrumentSpec{}, Stp::CancelTaker);
  NullSink s;
  SECTION("IOC cancels the remainder") {
    const auto r = m.submit(req(1, 7, Side::Buy, OrdType::IOC, 1001, 12), s);
    REQUIRE(r.filled == 10);
    REQUIRE(r.cancelled == 2);
    REQUIRE(r.rested == 0);
  }
  SECTION("FOK is all or nothing and leaves the book untouched on reject") {
    const auto r = m.submit(req(1, 7, Side::Buy, OrdType::FOK, 1002, 21), s);
    REQUIRE(r.reject == Reject::FokUnfillable);
    REQUIRE(s.fills.empty());
    REQUIRE(b.level_qty(Side::Sell, 1001) == 10);
    const auto ok = m.submit(req(2, 7, Side::Buy, OrdType::FOK, 1002, 20), s);
    REQUIRE(ok.filled == 20);
  }
  SECTION("post-only rejects when it would cross") {
    REQUIRE(m.submit(req(1, 7, Side::Buy, OrdType::PostOnly, 1001, 1), s).reject == Reject::WouldCross);
    const auto r = m.submit(req(2, 7, Side::Buy, OrdType::PostOnly, 1000, 1), s);
    REQUIRE(r.rested == 1);
  }
  SECTION("market order walks without a limit") {
    const auto r = m.submit(req(1, 7, Side::Sell, OrdType::Market, 0, 4), s);
    REQUIRE(r.filled == 4);
    REQUIRE(s.fills[0].px == 999);
    Book empty(10, 8);
    Matcher m2(empty, InstrumentSpec{}, Stp::CancelTaker);
    REQUIRE(m2.submit(req(9, 7, Side::Sell, OrdType::Market, 0, 4), s).reject == Reject::NoLiquidity);
  }
}

TEST_CASE("tick and lot validation", "[matching]") {
  Book b(10, 64);
  InstrumentSpec spec;
  spec.tick_multiple = 5;
  spec.lot_multiple = 10;
  Matcher m(b, spec, Stp::CancelTaker);
  NullSink s;
  REQUIRE(m.submit(req(1, 7, Side::Buy, OrdType::Limit, 1001, 10), s).reject == Reject::BadTick);
  REQUIRE(m.submit(req(2, 7, Side::Buy, OrdType::Limit, 1000, 15), s).reject == Reject::BadQty);
  REQUIRE(m.submit(req(3, 7, Side::Buy, OrdType::Limit, 1000, 0), s).reject == Reject::BadQty);
  REQUIRE(m.submit(req(4, 7, Side::Buy, OrdType::Limit, -5, 10), s).reject == Reject::BadPrice);
  REQUIRE(m.submit(req(5, 7, Side::Buy, OrdType::Limit, 1000, 20), s).rested == 20);
  REQUIRE(m.submit(req(5, 7, Side::Buy, OrdType::Limit, 995, 20), s).reject == Reject::DuplicateId);
}

TEST_CASE("self-trade prevention modes", "[matching]") {
  Book b(10, 64);
  NullSink s;
  SECTION("cancel taker") {
    b.add(10, Side::Sell, 1001, 5, 7, OwnerClass::Agent, 0);
    b.add(11, Side::Sell, 1001, 5, 8, OwnerClass::Agent, 0);
    Matcher m(b, InstrumentSpec{}, Stp::CancelTaker);
    const auto r = m.submit(req(1, 7, Side::Buy, OrdType::Limit, 1001, 8), s);
    REQUIRE(r.filled == 0);
    REQUIRE(r.cancelled == 8);
    REQUIRE(b.level_qty(Side::Sell, 1001) == 10);
  }
  SECTION("cancel maker") {
    b.add(10, Side::Sell, 1001, 5, 7, OwnerClass::Agent, 0);
    b.add(11, Side::Sell, 1001, 5, 8, OwnerClass::Agent, 0);
    Matcher m(b, InstrumentSpec{}, Stp::CancelMaker);
    const auto r = m.submit(req(1, 7, Side::Buy, OrdType::Limit, 1001, 8), s);
    REQUIRE(r.filled == 5);
    REQUIRE(r.rested == 3);
    REQUIRE(s.removed == std::vector<OrderId>{10});
    REQUIRE(b.best_bid() == 1001);
  }
  REQUIRE(b.check_invariants().empty());
}

TEST_CASE("peek_take is read-only and skips STP-blocked liquidity", "[matching]") {
  Book b(10, 64);
  seed_asks(b);
  b.add(200, Side::Sell, 1001, 100, 7, OwnerClass::Own, 0);
  Matcher m(b, InstrumentSpec{}, Stp::CancelTaker);
  std::vector<std::pair<Px, Qty>> got;
  const Qty q =
      m.peek_take(Side::Buy, 1002, true, 14, 7, kMaskAll, [&](Px p, Qty x) { got.emplace_back(p, x); });
  REQUIRE(q == 14);
  REQUIRE(got == std::vector<std::pair<Px, Qty>>{{1001, 10}, {1002, 4}});
  REQUIRE(b.level_qty(Side::Sell, 1001) == 110);  // unchanged
}

TEST_CASE("take_mask consumes only the selected classes", "[matching]") {
  Book b(10, 64);
  b.add(1, Side::Sell, 1001, 5, 0, OwnerClass::Hist, 0);
  b.add(2, Side::Sell, 1001, 5, 1, OwnerClass::Own, 0);
  b.add(3, Side::Sell, 1001, 5, 0, OwnerClass::Hist, 0);
  Matcher m(b, InstrumentSpec{}, Stp::CancelTaker);
  NullSink s;
  REQUIRE(m.take_mask(Side::Buy, 1001, 8, kMaskHist, 0, 99, s) == 8);
  REQUIRE(b.level_cls_qty(Side::Sell, 1001, OwnerClass::Own) == 5);
  REQUIRE(b.level_cls_qty(Side::Sell, 1001, OwnerClass::Hist) == 2);
}
