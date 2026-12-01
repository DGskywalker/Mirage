#include "mirage/book.hpp"

#include <bit>
#include <sstream>

namespace mirage {

const char* reject_name(Reject r) {
  switch (r) {
    case Reject::None:
      return "None";
    case Reject::BadQty:
      return "BadQty";
    case Reject::BadTick:
      return "BadTick";
    case Reject::BadPrice:
      return "BadPrice";
    case Reject::WouldCross:
      return "WouldCross";
    case Reject::FokUnfillable:
      return "FokUnfillable";
    case Reject::DuplicateId:
      return "DuplicateId";
    case Reject::UnknownId:
      return "UnknownId";
    case Reject::RiskMaxQty:
      return "RiskMaxQty";
    case Reject::RiskMaxNotional:
      return "RiskMaxNotional";
    case Reject::RiskPosition:
      return "RiskPosition";
    case Reject::RiskPriceBand:
      return "RiskPriceBand";
    case Reject::RiskThrottle:
      return "RiskThrottle";
    case Reject::RiskKillSwitch:
      return "RiskKillSwitch";
    case Reject::NoLiquidity:
      return "NoLiquidity";
    case Reject::StpCancel:
      return "StpCancel";
  }
  return "Unknown";
}

// ---------------------------------------------------------------- IdMap
IdMap::IdMap(std::size_t capacity_pow2) {
  std::size_t c = 16;
  while (c < capacity_pow2) c <<= 1;
  keys_.assign(c, kEmpty);
  vals_.assign(c, kNil);
}

bool IdMap::insert(OrderId k, std::uint32_t v) {
  if ((used_ + 1) * 10 > keys_.size() * 7) grow();
  const std::size_t mask = keys_.size() - 1;
  std::size_t i = mix(k) & mask;
  std::size_t tomb = keys_.size();
  while (true) {
    const OrderId cur = keys_[i];
    if (cur == kEmpty) break;
    if (cur == k) return false;
    if (cur == kTomb && tomb == keys_.size()) tomb = i;
    i = (i + 1) & mask;
  }
  if (tomb != keys_.size()) {
    i = tomb;
  } else {
    ++used_;
  }
  keys_[i] = k;
  vals_[i] = v;
  ++size_;
  return true;
}

std::uint32_t IdMap::find(OrderId k) const {
  const std::size_t mask = keys_.size() - 1;
  std::size_t i = mix(k) & mask;
  while (true) {
    const OrderId cur = keys_[i];
    if (cur == kEmpty) return kNil;
    if (cur == k) return vals_[i];
    i = (i + 1) & mask;
  }
}

bool IdMap::erase(OrderId k) {
  const std::size_t mask = keys_.size() - 1;
  std::size_t i = mix(k) & mask;
  while (true) {
    const OrderId cur = keys_[i];
    if (cur == kEmpty) return false;
    if (cur == k) {
      keys_[i] = kTomb;
      vals_[i] = kNil;
      --size_;
      return true;
    }
    i = (i + 1) & mask;
  }
}

void IdMap::grow() {
  ++grows_;
  std::vector<OrderId> ok = std::move(keys_);
  std::vector<std::uint32_t> ov = std::move(vals_);
  // Double only if genuinely full of live keys; otherwise rehash to purge tombstones.
  const std::size_t nc = (size_ * 10 > ok.size() * 4) ? ok.size() * 2 : ok.size();
  keys_.assign(nc, kEmpty);
  vals_.assign(nc, kNil);
  size_ = 0;
  used_ = 0;
  for (std::size_t i = 0; i < ok.size(); ++i) {
    if (ok[i] != kEmpty && ok[i] != kTomb) insert(ok[i], ov[i]);
  }
}

// ---------------------------------------------------------------- Book
Book::Book(unsigned log2_levels, std::size_t order_capacity)
    : nlev_(std::size_t{1} << log2_levels), ids_(order_capacity * 2) {
  bids_.assign(nlev_, Level{});
  asks_.assign(nlev_, Level{});
  bid_bits_.assign(nlev_ / 64, 0);
  ask_bits_.assign(nlev_ / 64, 0);
  pool_.reserve(order_capacity);
  free_.reserve(order_capacity);
}

void Book::clear() {
  for (auto& l : bids_) l = Level{};
  for (auto& l : asks_) l = Level{};
  std::fill(bid_bits_.begin(), bid_bits_.end(), 0);
  std::fill(ask_bits_.begin(), ask_bits_.end(), 0);
  pool_.clear();
  free_.clear();
  ids_ = IdMap(pool_.capacity() * 2);
  best_bid_ = best_ask_ = kNoPx;
  based_ = false;
  arrival_ = 0;
  stats_ = BookStats{};
}

std::int64_t Book::prev_set(Side s, std::int64_t i) const {
  if (i < 0) return -1;
  if (i >= static_cast<std::int64_t>(nlev_)) i = static_cast<std::int64_t>(nlev_) - 1;
  const auto& bits = side_bits(s);
  std::int64_t w = i >> 6;
  const unsigned b = static_cast<unsigned>(i & 63);
  std::uint64_t word = bits[static_cast<std::size_t>(w)] & (b == 63 ? ~0ull : ((1ull << (b + 1)) - 1));
  while (true) {
    if (word) return w * 64 + 63 - std::countl_zero(word);
    if (w == 0) return -1;
    --w;
    word = bits[static_cast<std::size_t>(w)];
  }
}

std::int64_t Book::next_set(Side s, std::int64_t i) const {
  if (i < 0) i = 0;
  if (i >= static_cast<std::int64_t>(nlev_)) return -1;
  const auto& bits = side_bits(s);
  const std::int64_t nw = static_cast<std::int64_t>(bits.size());
  std::int64_t w = i >> 6;
  const unsigned b = static_cast<unsigned>(i & 63);
  std::uint64_t word = bits[static_cast<std::size_t>(w)] & (~0ull << b);
  while (true) {
    if (word) return w * 64 + std::countr_zero(word);
    if (++w >= nw) return -1;
    word = bits[static_cast<std::size_t>(w)];
  }
}

bool Book::ensure_range(Px px) {
  if (px <= 0) return false;
  if (!based_) {
    base_ = px - static_cast<Px>(nlev_ / 2);
    based_ = true;
  }
  if (in_range(px)) return true;
  if (ids_.size() == 0) {
    base_ = px - static_cast<Px>(nlev_ / 2);
    return true;
  }
  // occupied range
  Px lo = px, hi = px;
  for (Side s : {Side::Buy, Side::Sell}) {
    const auto a = next_set(s, 0);
    const auto b = prev_set(s, static_cast<std::int64_t>(nlev_) - 1);
    if (a >= 0) lo = std::min(lo, base_ + a);
    if (b >= 0) hi = std::max(hi, base_ + b);
  }
  if (hi - lo + 1 > static_cast<Px>(nlev_)) return false;
  recentre(lo, hi);
  return true;
}

void Book::recentre(Px lo, Px hi) {
  ++stats_.recentres;
  Px nb = (lo + hi) / 2 - static_cast<Px>(nlev_ / 2);
  if (nb > lo) nb = lo;
  if (hi >= nb + static_cast<Px>(nlev_)) nb = hi - static_cast<Px>(nlev_) + 1;
  std::vector<Level> nbids(nlev_), nasks(nlev_);
  std::vector<std::uint64_t> nbb(nlev_ / 64, 0), nab(nlev_ / 64, 0);
  for (std::size_t i = 0; i < nlev_; ++i) {
    const Px px = base_ + static_cast<Px>(i);
    if (bids_[i].count) {
      const auto j = static_cast<std::size_t>(px - nb);
      nbids[j] = bids_[i];
      nbb[j >> 6] |= 1ull << (j & 63);
    }
    if (asks_[i].count) {
      const auto j = static_cast<std::size_t>(px - nb);
      nasks[j] = asks_[i];
      nab[j >> 6] |= 1ull << (j & 63);
    }
  }
  bids_.swap(nbids);
  asks_.swap(nasks);
  bid_bits_.swap(nbb);
  ask_bits_.swap(nab);
  base_ = nb;
}

std::uint32_t Book::alloc_node() {
  if (!free_.empty()) {
    const auto i = free_.back();
    free_.pop_back();
    return i;
  }
  const auto cap = pool_.capacity();
  pool_.emplace_back();
  if (pool_.capacity() != cap) ++stats_.pool_grows;
  return static_cast<std::uint32_t>(pool_.size() - 1);
}

bool Book::add(OrderId id, Side side, Px px, Qty qty, OwnerId owner, OwnerClass cls, Ts ts) {
  if (qty <= 0 || id == 0 || id == ~0ull) return false;
  if (ids_.find(id) != kNil) return false;
  if (!ensure_range(px)) return false;
  const std::uint32_t idx = alloc_node();
  OrderNode& n = pool_[idx];
  n.id = id;
  n.px = px;
  n.qty = qty;
  n.ts = ts;
  n.arrival = ++arrival_;
  n.owner = owner;
  n.side = side;
  n.cls = cls;
  n.alive = true;
  const auto li = static_cast<std::size_t>(px - base_);
  Level& L = side_levels(side)[li];
  n.prev = L.tail;
  n.next = kNil;
  if (L.tail != kNil) {
    pool_[L.tail].next = idx;
  } else {
    L.head = idx;
  }
  L.tail = idx;
  ++L.count;
  L.total += qty;
  L.cls_qty[static_cast<int>(cls)] += qty;
  set_bit(side, li);
  ids_.insert(id, idx);
  if (side == Side::Buy) {
    if (best_bid_ == kNoPx || px > best_bid_) best_bid_ = px;
  } else {
    if (best_ask_ == kNoPx || px < best_ask_) best_ask_ = px;
  }
  ++stats_.adds;
  return true;
}

void Book::refresh_best_after_empty(Side s, Px px) {
  if (s == Side::Buy) {
    if (px == best_bid_) {
      const auto j = prev_set(Side::Buy, px - base_ - 1);
      best_bid_ = j < 0 ? kNoPx : base_ + j;
    }
  } else {
    if (px == best_ask_) {
      const auto j = next_set(Side::Sell, px - base_ + 1);
      best_ask_ = j < 0 ? kNoPx : base_ + j;
    }
  }
}

void Book::unlink(std::uint32_t idx) {
  OrderNode& n = pool_[idx];
  const auto li = static_cast<std::size_t>(n.px - base_);
  Level& L = side_levels(n.side)[li];
  if (n.prev != kNil) {
    pool_[n.prev].next = n.next;
  } else {
    L.head = n.next;
  }
  if (n.next != kNil) {
    pool_[n.next].prev = n.prev;
  } else {
    L.tail = n.prev;
  }
  --L.count;
  L.total -= n.qty;
  L.cls_qty[static_cast<int>(n.cls)] -= n.qty;
  ids_.erase(n.id);
  n.alive = false;
  n.qty = 0;
  n.prev = n.next = kNil;
  free_.push_back(idx);
  if (L.count == 0) {
    clr_bit(n.side, li);
    refresh_best_after_empty(n.side, n.px);
  }
}

bool Book::cancel(OrderId id) {
  const auto idx = ids_.find(id);
  if (idx == kNil) return false;
  unlink(idx);
  ++stats_.cancels;
  return true;
}

Qty Book::reduce_idx(std::uint32_t idx, Qty by) {
  OrderNode& n = pool_[idx];
  if (by > n.qty) by = n.qty;
  if (by <= 0) return n.qty;
  ++stats_.reduces;
  if (by == n.qty) {
    unlink(idx);
    return 0;
  }
  n.qty -= by;
  Level& L = side_levels(n.side)[static_cast<std::size_t>(n.px - base_)];
  L.total -= by;
  L.cls_qty[static_cast<int>(n.cls)] -= by;
  return n.qty;
}

void Book::grow_idx(std::uint32_t idx, Qty by) {
  if (by <= 0) return;
  OrderNode& n = pool_[idx];
  n.qty += by;
  Level& L = side_levels(n.side)[static_cast<std::size_t>(n.px - base_)];
  L.total += by;
  L.cls_qty[static_cast<int>(n.cls)] += by;
}

Qty Book::reduce(OrderId id, Qty by) {
  const auto idx = ids_.find(id);
  if (idx == kNil) return 0;
  return reduce_idx(idx, by);
}

Qty Book::level_mask_qty(Side s, Px px, std::uint32_t mask) const {
  const Level* l = level(s, px);
  if (!l) return 0;
  Qty q = 0;
  for (int c = 0; c < kNumClasses; ++c)
    if (mask & (1u << c)) q += l->cls_qty[c];
  return q;
}

Px Book::next_worse(Side s, Px px) const {
  if (s == Side::Buy) {
    const auto j = prev_set(s, px - base_ - 1);
    return j < 0 ? kNoPx : base_ + j;
  }
  const auto j = next_set(s, px - base_ + 1);
  return j < 0 ? kNoPx : base_ + j;
}

Px Book::best_masked(Side s, std::uint32_t mask, int max_levels) const {
  Px px = best(s);
  if (mask == kMaskAll) return px;
  for (int k = 0; px != kNoPx && k < max_levels; ++k) {
    if (level_mask_qty(s, px, mask) > 0) return px;
    px = next_worse(s, px);
  }
  return kNoPx;
}

Px Book::best_excluding_owner(Side s, OwnerId owner, Qty* qty_out, int max_levels) const {
  Px px = best(s);
  for (int k = 0; px != kNoPx && k < max_levels; ++k) {
    const Level* l = level(s, px);
    Qty q = 0;
    for (auto i = l->head; i != kNil; i = pool_[i].next)
      if (pool_[i].owner != owner) q += pool_[i].qty;
    if (q > 0) {
      if (qty_out) *qty_out = q;
      return px;
    }
    px = next_worse(s, px);
  }
  if (qty_out) *qty_out = 0;
  return kNoPx;
}

L1 Book::l1() const {
  L1 r;
  r.bid = best_bid_;
  r.ask = best_ask_;
  r.bid_qty = level_qty(Side::Buy, best_bid_);
  r.ask_qty = level_qty(Side::Sell, best_ask_);
  return r;
}

L1 Book::l1_masked(std::uint32_t mask) const {
  if (mask == kMaskAll) return l1();
  L1 r;
  r.bid = best_masked(Side::Buy, mask);
  r.ask = best_masked(Side::Sell, mask);
  r.bid_qty = r.bid == kNoPx ? 0 : level_mask_qty(Side::Buy, r.bid, mask);
  r.ask_qty = r.ask == kNoPx ? 0 : level_mask_qty(Side::Sell, r.ask, mask);
  return r;
}

std::size_t Book::depth(Side s, std::size_t n, Px* px, Qty* qty, std::uint32_t mask) const {
  std::size_t k = 0;
  Px p = best(s);
  while (p != kNoPx && k < n) {
    const Qty q = level_mask_qty(s, p, mask);
    if (q > 0) {
      px[k] = p;
      qty[k] = q;
      ++k;
    }
    p = next_worse(s, p);
  }
  return k;
}

Qty Book::queue_ahead(OrderId id) const {
  const auto idx = ids_.find(id);
  if (idx == kNil) return 0;
  const OrderNode& n = pool_[idx];
  Qty ahead = 0;
  for (auto i = level(n.side, n.px)->head; i != idx && i != kNil; i = pool_[i].next) ahead += pool_[i].qty;
  return ahead;
}

Qty Book::side_total(Side s, std::uint32_t mask) const {
  Qty t = 0;
  for (Px p = best(s); p != kNoPx; p = next_worse(s, p)) t += level_mask_qty(s, p, mask);
  return t;
}

void Book::collect_class(OwnerClass c, std::vector<OrderId>& out) const {
  for (Side s : {Side::Buy, Side::Sell}) {
    for (Px p = best(s); p != kNoPx; p = next_worse(s, p)) {
      const Level* l = level(s, p);
      if (l->cls_qty[static_cast<int>(c)] == 0) continue;
      for (auto i = l->head; i != kNil; i = pool_[i].next)
        if (pool_[i].cls == c) out.push_back(pool_[i].id);
    }
  }
}

std::string Book::check_invariants() const {
  std::ostringstream err;
  std::size_t nodes = 0;
  for (Side s : {Side::Buy, Side::Sell}) {
    const auto& lv = side_levels(s);
    const auto& bits = side_bits(s);
    for (std::size_t i = 0; i < nlev_; ++i) {
      const Level& L = lv[i];
      const bool bit = (bits[i >> 6] >> (i & 63)) & 1u;
      if (bit != (L.count > 0)) err << "bit mismatch at " << i << ";";
      Qty tot = 0, cq[kNumClasses] = {0, 0, 0};
      std::uint32_t cnt = 0;
      std::uint32_t prev = kNil;
      std::uint64_t last_arrival = 0;
      for (auto j = L.head; j != kNil; j = pool_[j].next) {
        const OrderNode& n = pool_[j];
        if (!n.alive) err << "dead node in queue;";
        if (n.side != s) err << "side mismatch;";
        if (n.px != base_ + static_cast<Px>(i)) err << "px mismatch;";
        if (n.prev != prev) err << "prev link broken;";
        if (n.qty <= 0) err << "non-positive qty;";
        if (n.arrival <= last_arrival) err << "FIFO order broken;";
        if (ids_.find(n.id) != j) err << "id map mismatch;";
        last_arrival = n.arrival;
        tot += n.qty;
        cq[static_cast<int>(n.cls)] += n.qty;
        ++cnt;
        prev = j;
        if (cnt > pool_.size()) {
          err << "cycle;";
          break;
        }
      }
      if (prev != L.tail) err << "tail mismatch;";
      if (cnt != L.count) err << "count mismatch;";
      if (tot != L.total) err << "total mismatch;";
      for (int c = 0; c < kNumClasses; ++c)
        if (cq[c] != L.cls_qty[c]) err << "class qty mismatch;";
      nodes += cnt;
    }
  }
  if (nodes != ids_.size()) err << "id map size " << ids_.size() << " != nodes " << nodes << ";";
  // best prices
  {
    const auto jb = prev_set(Side::Buy, static_cast<std::int64_t>(nlev_) - 1);
    const Px bb = jb < 0 ? kNoPx : base_ + jb;
    if (bb != best_bid_) err << "best bid stale;";
    const auto ja = next_set(Side::Sell, 0);
    const Px ba = ja < 0 ? kNoPx : base_ + ja;
    if (ba != best_ask_) err << "best ask stale;";
  }
  if (best_bid_ != kNoPx && best_ask_ != kNoPx && best_bid_ >= best_ask_) err << "book crossed;";
  return err.str();
}

}  // namespace mirage
