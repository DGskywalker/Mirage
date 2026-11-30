// Matching-engine fuzz target. Decodes the input as a stream of 8-byte operations and
// checks, after every operation:
//   * structural book invariants (aggregates, bitmaps, links, best prices, not crossed)
//   * quantity conservation per order
//   * FIFO priority and price priority of fills within one taker
//   * every fill at or better than the taker's limit; makers fill at their own price
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <unordered_map>
#include <vector>

#include "mirage/matching.hpp"

using namespace mirage;

namespace {

struct Track {
  Qty submitted = 0, taker = 0, maker = 0, rested = 0, cancel_submit = 0, cancel_rest = 0, reduced = 0;
  std::uint64_t arrival = 0;
  Side side = Side::Buy;
  Px px = 0;
};

[[noreturn]] void fail(const char* what, long long a = 0, long long b = 0) {
  std::fprintf(stderr, "INVARIANT VIOLATION: %s (%lld, %lld)\n", what, a, b);
  std::abort();
}

struct Sink {
  std::unordered_map<OrderId, Track>* t;
  std::vector<Fill> fills;
  void on_fill(const Fill& f) {
    fills.push_back(f);
    (*t)[f.maker_id].maker += f.qty;
  }
  void on_maker_removed(const OrderNode& n, Reject) { (*t)[n.id].cancel_rest += n.qty; }
};

}  // namespace

extern "C" int LLVMFuzzerTestOneInput(const std::uint8_t* data, std::size_t size) {
  Book book(9, 256);  // small window to exercise recentring
  const Stp stp_mode = size > 0 ? static_cast<Stp>(data[0] % 3) : Stp::CancelTaker;
  Matcher m(book, InstrumentSpec{}, stp_mode);
  std::unordered_map<OrderId, Track> tr;
  std::vector<OrderId> ids;
  std::uint64_t arrival = 0;
  OrderId next_id = 1;
  const Px base = 10000;
  for (std::size_t off = 1; off + 8 <= size; off += 8) {
    const std::uint8_t* p = data + off;
    const int op = p[0] % 4;
    const Side side = (p[1] & 1) ? Side::Sell : Side::Buy;
    const auto type = static_cast<OrdType>(p[2] % 5);
    const Px px = base + static_cast<Px>(static_cast<std::int8_t>(p[3])) * ((p[7] & 0x80) ? 3 : 1);
    const Qty qty = static_cast<Qty>(p[4] | ((p[5] & 0x0F) << 8));
    const OwnerId owner = p[6] % 4;
    const auto cls = static_cast<OwnerClass>(owner % 3);
    if (op == 0) {
      const OrderId id = next_id++;
      Sink s{&tr, {}};
      Track& t = tr[id];
      t.submitted = qty;
      t.side = side;
      t.px = px;
      t.arrival = ++arrival;
      const auto r = m.submit(OrderRequest{id, owner, cls, side, type, px, qty, 0}, s);
      if (r.reject != Reject::None) {
        if (!s.fills.empty()) fail("rejected order produced fills");
        t.cancel_submit += qty;
      } else {
        t.taker += r.filled;
        t.rested += r.rested;
        t.cancel_submit += r.cancelled;
        if (r.filled + r.rested + r.cancelled != qty) fail("taker conservation", r.filled + r.rested + r.cancelled, qty);
        if (r.rested) {
          ids.push_back(id);
          tr[id].arrival = book.find(id)->arrival;
        }
      }
      Px last_px = kNoPx;
      std::uint64_t last_arr = 0;
      for (const Fill& f : s.fills) {
        if (f.qty <= 0) fail("non-positive fill");
        if (type != OrdType::Market) {
          if (side == Side::Buy && f.px > px) fail("buy filled above limit", f.px, px);
          if (side == Side::Sell && f.px < px) fail("sell filled below limit", f.px, px);
        }
        const Track& mk = tr[f.maker_id];
        if (mk.px != f.px) fail("maker not filled at its own price", mk.px, f.px);
        if (last_px != kNoPx) {
          if (side == Side::Buy && f.px < last_px) fail("price priority (buy)");
          if (side == Side::Sell && f.px > last_px) fail("price priority (sell)");
          if (f.px == last_px && mk.arrival <= last_arr) fail("FIFO priority", static_cast<long long>(mk.arrival),
                                                               static_cast<long long>(last_arr));
        }
        last_px = f.px;
        last_arr = mk.arrival;
      }
    } else if (op == 1 && !ids.empty()) {
      const std::size_t i = (p[3] | (p[4] << 8)) % ids.size();
      const OrderNode* n = book.find(ids[i]);
      if (n) {
        tr[ids[i]].cancel_rest += n->qty;
        book.cancel(ids[i]);
      }
      ids[i] = ids.back();
      ids.pop_back();
    } else if (op == 2 && !ids.empty()) {
      const std::size_t i = (p[3] | (p[4] << 8)) % ids.size();
      const OrderNode* n = book.find(ids[i]);
      if (n) {
        const Qty by = std::min<Qty>(n->qty, qty % 64 + 1);
        tr[ids[i]].reduced += by;
        book.reduce(ids[i], by);
      }
    } else if (op == 3) {
      // read-only walk must not change anything
      const std::string before = book.check_invariants();
      const Qty tot_before = book.side_total(opposite(side), kMaskAll);
      Qty seen = 0;
      m.peek_take(side, px, type != OrdType::Market, qty, owner, kMaskAll, [&](Px, Qty q) { seen += q; });
      if (book.side_total(opposite(side), kMaskAll) != tot_before) fail("peek_take mutated the book");
      if (seen > qty) fail("peek_take overfilled");
      (void)before;
    }
    const std::string err = book.check_invariants();
    if (!err.empty()) {
      std::fprintf(stderr, "%s\n", err.c_str());
      fail("book invariants");
    }
  }
  // final per-order conservation: what rested is either filled as maker, reduced,
  // cancelled after resting, or still resting
  for (const auto& [id, t] : tr) {
    const OrderNode* n = book.find(id);
    const Qty resting = n ? n->qty : 0;
    if (t.rested != t.maker + t.reduced + t.cancel_rest + resting)
      fail("resting conservation", t.rested, t.maker + t.reduced + t.cancel_rest + resting);
    if (t.submitted != t.taker + t.rested + t.cancel_submit) fail("submit conservation", t.submitted, t.taker);
  }
  return 0;
}
