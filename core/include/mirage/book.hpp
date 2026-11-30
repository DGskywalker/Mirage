#pragma once
// L3 market-by-order book. See docs/design/01_matching_engine.md.
#include <cstdint>
#include <string>
#include <vector>

#include "mirage/types.hpp"

namespace mirage {

// Open-addressing hash map OrderId -> pool index. Keys 0 and ~0 are reserved.
class IdMap {
 public:
  explicit IdMap(std::size_t capacity_pow2 = 1 << 16);
  bool insert(OrderId k, std::uint32_t v);  // false if present
  std::uint32_t find(OrderId k) const;      // kNil if absent
  bool erase(OrderId k);
  std::size_t size() const { return size_; }
  std::size_t capacity() const { return keys_.size(); }
  std::uint64_t grows() const { return grows_; }

 private:
  static constexpr OrderId kEmpty = 0;
  static constexpr OrderId kTomb = ~0ull;
  static std::uint64_t mix(std::uint64_t x) {
    x ^= x >> 33;
    x *= 0xFF51AFD7ED558CCDull;
    x ^= x >> 33;
    return x;
  }
  void grow();
  std::vector<OrderId> keys_;
  std::vector<std::uint32_t> vals_;
  std::size_t size_ = 0;
  std::size_t used_ = 0;  // size + tombstones
  std::uint64_t grows_ = 0;
};

struct OrderNode {
  OrderId id = 0;
  Px px = 0;
  Qty qty = 0;
  Ts ts = 0;
  std::uint64_t arrival = 0;  // global arrival sequence (FIFO witness)
  std::uint32_t prev = kNil;
  std::uint32_t next = kNil;
  OwnerId owner = 0;
  Side side = Side::Buy;
  OwnerClass cls = OwnerClass::Hist;
  bool alive = false;
};

struct Level {
  std::uint32_t head = kNil;
  std::uint32_t tail = kNil;
  std::uint32_t count = 0;
  Qty total = 0;
  Qty cls_qty[kNumClasses] = {0, 0, 0};
};

struct BookStats {
  std::uint64_t adds = 0, cancels = 0, reduces = 0, recentres = 0, pool_grows = 0;
};

class Book {
 public:
  explicit Book(unsigned log2_levels = 17, std::size_t order_capacity = 1 << 15);

  // Append an order at the back of its level. Returns false on duplicate id, non-positive
  // qty, or a price that cannot be represented even after recentring.
  bool add(OrderId id, Side side, Px px, Qty qty, OwnerId owner, OwnerClass cls, Ts ts);
  bool cancel(OrderId id);
  // Reduce by `by` lots (clamped). Removes the order if it reaches zero. Returns remaining.
  Qty reduce(OrderId id, Qty by);
  // Reduce a node by pool index (used by the matcher while walking a queue).
  Qty reduce_idx(std::uint32_t idx, Qty by);
  // Increase the qty of an order in place (keeps queue position). Used to coalesce
  // historical liquidity at the tail of a level.
  void grow_idx(std::uint32_t idx, Qty by);

  std::uint32_t find_idx(OrderId id) const { return ids_.find(id); }
  const OrderNode* find(OrderId id) const {
    const auto i = ids_.find(id);
    return i == kNil ? nullptr : &pool_[i];
  }
  const OrderNode& node(std::uint32_t idx) const { return pool_[idx]; }

  bool has_bid() const { return best_bid_ != kNoPx; }
  bool has_ask() const { return best_ask_ != kNoPx; }
  Px best_bid() const { return best_bid_; }
  Px best_ask() const { return best_ask_; }
  Px best(Side s) const { return s == Side::Buy ? best_bid_ : best_ask_; }

  bool in_range(Px px) const { return px >= base_ && px < base_ + static_cast<Px>(nlev_); }
  const Level* level(Side s, Px px) const {
    if (!in_range(px)) return nullptr;
    return &side_levels(s)[static_cast<std::size_t>(px - base_)];
  }
  Qty level_qty(Side s, Px px) const {
    const Level* l = level(s, px);
    return l ? l->total : 0;
  }
  Qty level_cls_qty(Side s, Px px, OwnerClass c) const {
    const Level* l = level(s, px);
    return l ? l->cls_qty[static_cast<int>(c)] : 0;
  }
  Qty level_mask_qty(Side s, Px px, std::uint32_t mask) const;
  std::uint32_t head(Side s, Px px) const {
    const Level* l = level(s, px);
    return l ? l->head : kNil;
  }

  // Next non-empty level strictly worse than `px` on side `s` (lower for bids, higher for
  // asks). Returns kNoPx if none.
  Px next_worse(Side s, Px px) const;
  // Best price on side `s` whose liquidity restricted to `mask` is non-zero.
  Px best_masked(Side s, std::uint32_t mask, int max_levels = 1 << 20) const;
  // Best price on side `s` having liquidity not owned by `owner`, and that liquidity.
  Px best_excluding_owner(Side s, OwnerId owner, Qty* qty_out, int max_levels = 64) const;

  L1 l1() const;
  L1 l1_masked(std::uint32_t mask) const;
  // Up to n levels of aggregated (masked) depth from the touch. Returns levels written.
  std::size_t depth(Side s, std::size_t n, Px* px, Qty* qty, std::uint32_t mask = kMaskAll) const;
  // Quantity resting ahead of the order in its level's queue.
  Qty queue_ahead(OrderId id) const;
  Qty side_total(Side s, std::uint32_t mask) const;

  std::size_t order_count() const { return ids_.size(); }
  Px base() const { return base_; }
  std::size_t levels() const { return nlev_; }
  const BookStats& stats() const { return stats_; }
  std::size_t pool_capacity() const { return pool_.capacity(); }

  // Collect ids of all orders of a class, in (side, best->worst, FIFO) order.
  void collect_class(OwnerClass c, std::vector<OrderId>& out) const;

  // Full structural validation. Returns empty string if consistent.
  std::string check_invariants() const;
  void clear();

 private:
  std::vector<Level>& side_levels(Side s) { return s == Side::Buy ? bids_ : asks_; }
  const std::vector<Level>& side_levels(Side s) const { return s == Side::Buy ? bids_ : asks_; }
  std::vector<std::uint64_t>& side_bits(Side s) { return s == Side::Buy ? bid_bits_ : ask_bits_; }
  const std::vector<std::uint64_t>& side_bits(Side s) const { return s == Side::Buy ? bid_bits_ : ask_bits_; }
  void set_bit(Side s, std::size_t i) { side_bits(s)[i >> 6] |= (1ull << (i & 63)); }
  void clr_bit(Side s, std::size_t i) { side_bits(s)[i >> 6] &= ~(1ull << (i & 63)); }
  // highest set index <= i, or -1
  std::int64_t prev_set(Side s, std::int64_t i) const;
  // lowest set index >= i, or -1
  std::int64_t next_set(Side s, std::int64_t i) const;
  bool ensure_range(Px px);
  void recentre(Px lo, Px hi);
  void unlink(std::uint32_t idx);
  std::uint32_t alloc_node();
  void refresh_best_after_empty(Side s, Px px);

  std::size_t nlev_;
  Px base_ = 0;
  bool based_ = false;
  std::vector<Level> bids_, asks_;
  std::vector<std::uint64_t> bid_bits_, ask_bits_;
  std::vector<OrderNode> pool_;
  std::vector<std::uint32_t> free_;
  IdMap ids_;
  Px best_bid_ = kNoPx;
  Px best_ask_ = kNoPx;
  std::uint64_t arrival_ = 0;
  BookStats stats_;
};

}  // namespace mirage
