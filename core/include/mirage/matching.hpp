#pragma once
// Price-time priority matching engine over the L3 book.
// Sinks must not mutate the book re-entrantly from on_fill / on_maker_removed; the
// simulation defers reactions through kernel events.
#include <algorithm>

#include "mirage/book.hpp"

namespace mirage {

struct OrderRequest {
  OrderId id = 0;
  OwnerId owner = 0;
  OwnerClass cls = OwnerClass::Own;
  Side side = Side::Buy;
  OrdType type = OrdType::Limit;
  Px px = 0;
  Qty qty = 0;
  Ts ts = 0;
};

struct SubmitResult {
  Reject reject = Reject::None;
  Qty filled = 0;
  Qty rested = 0;
  Qty cancelled = 0;
  Px last_px = kNoPx;
};

inline bool crosses(Side taker, Px level_px, Px limit) {
  return taker == Side::Buy ? level_px <= limit : level_px >= limit;
}

class Matcher {
 public:
  Matcher(Book& book, InstrumentSpec spec, Stp stp) : book_(book), spec_(spec), stp_(stp) {}

  Reject validate(const OrderRequest& o) const;
  Book& book() { return book_; }
  const Book& book() const { return book_; }
  Stp stp() const { return stp_; }
  void set_stp(Stp s) { stp_ = s; }
  const InstrumentSpec& spec() const { return spec_; }

  // Quantity a taker could fill up to `limit`, counting only classes in `mask` and
  // excluding liquidity of `owner` when STP is active. Stops counting at `cap`.
  Qty fillable(Side taker, Px limit, bool has_limit, OwnerId owner, std::uint32_t mask, Qty cap) const;

  template <class Sink>
  SubmitResult submit(const OrderRequest& o, Sink& sink) {
    SubmitResult r;
    r.reject = validate(o);
    if (r.reject != Reject::None) return r;
    const bool has_limit = o.type != OrdType::Market;
    const Side ms = opposite(o.side);
    const Px opp = book_.best(ms);
    if (o.type == OrdType::PostOnly) {
      if (opp != kNoPx && crosses(o.side, opp, o.px)) {
        r.reject = Reject::WouldCross;
        return r;
      }
    }
    if (o.type == OrdType::FOK) {
      if (fillable(o.side, o.px, true, o.owner, kMaskAll, o.qty) < o.qty) {
        r.reject = Reject::FokUnfillable;
        return r;
      }
    }
    if (book_.find_idx(o.id) != kNil) {
      r.reject = Reject::DuplicateId;
      return r;
    }
    Qty remaining = o.qty;
    bool stop = false;
    if (o.type != OrdType::PostOnly) {
      Px p = opp;
      while (remaining > 0 && p != kNoPx && !stop) {
        if (has_limit && !crosses(o.side, p, o.px)) break;
        std::uint32_t idx = book_.head(ms, p);
        while (idx != kNil && remaining > 0) {
          const OrderNode& n = book_.node(idx);
          const std::uint32_t nxt = n.next;
          if (stp_ != Stp::None && n.owner == o.owner) {
            if (stp_ == Stp::CancelTaker) {
              stop = true;
              break;
            }
            sink.on_maker_removed(n, Reject::StpCancel);
            book_.reduce_idx(idx, n.qty);
            idx = nxt;
            continue;
          }
          const Qty q = std::min(remaining, n.qty);
          Fill f;
          f.ts = o.ts;
          f.taker_id = o.id;
          f.maker_id = n.id;
          f.taker_owner = o.owner;
          f.maker_owner = n.owner;
          f.px = p;
          f.qty = q;
          f.maker_remaining = n.qty - q;
          f.taker_side = o.side;
          f.taker_cls = o.cls;
          f.maker_cls = n.cls;
          book_.reduce_idx(idx, q);
          remaining -= q;
          r.filled += q;
          r.last_px = p;
          sink.on_fill(f);
          idx = nxt;
        }
        p = book_.next_worse(ms, p);
      }
    }
    if (remaining > 0) {
      const bool rests = (o.type == OrdType::Limit || o.type == OrdType::PostOnly) && !stop;
      if (rests && book_.add(o.id, o.side, o.px, remaining, o.owner, o.cls, o.ts)) {
        r.rested = remaining;
      } else {
        r.cancelled = remaining;
        if (r.filled == 0 && o.type == OrdType::Market) r.reject = Reject::NoLiquidity;
      }
    }
    return r;
  }

  // Historical aggression: consume resting liquidity of the classes in `mask`, FIFO, up to
  // `limit`. No STP (the tape is not a single participant). Used for replayed trades,
  // for crossing historical placements, and to re-apply consumption our passive order
  // absorbed when rho < 1.
  template <class Sink>
  Qty take_mask(Side taker, Px limit, Qty qty, std::uint32_t mask, Ts ts, OrderId taker_id, Sink& sink) {
    const Side ms = opposite(taker);
    Qty remaining = qty;
    Px p = book_.best(ms);
    while (remaining > 0 && p != kNoPx) {
      if (!crosses(taker, p, limit)) break;
      if (book_.level_mask_qty(ms, p, mask) > 0) {
        std::uint32_t idx = book_.head(ms, p);
        while (idx != kNil && remaining > 0) {
          const OrderNode& n = book_.node(idx);
          const std::uint32_t nxt = n.next;
          if (mask & cls_bit(n.cls)) {
            const Qty q = std::min(remaining, n.qty);
            Fill f;
            f.ts = ts;
            f.taker_id = taker_id;
            f.maker_id = n.id;
            f.taker_owner = kHistOwner;
            f.maker_owner = n.owner;
            f.px = p;
            f.qty = q;
            f.maker_remaining = n.qty - q;
            f.taker_side = taker;
            f.taker_cls = OwnerClass::Hist;
            f.maker_cls = n.cls;
            book_.reduce_idx(idx, q);
            remaining -= q;
            sink.on_fill(f);
          }
          idx = nxt;
        }
      }
      p = book_.next_worse(ms, p);
    }
    return qty - remaining;
  }

  // Read-only walk: what would a taker get? Calls f(px, qty) per level. Liquidity of
  // `owner` is skipped (it would be STP-blocked); only classes in `mask` count.
  template <class F>
  Qty peek_take(Side taker, Px limit, bool has_limit, Qty qty, OwnerId owner, std::uint32_t mask,
                F&& f) const {
    const Side ms = opposite(taker);
    Qty remaining = qty;
    Px p = book_.best(ms);
    while (remaining > 0 && p != kNoPx) {
      if (has_limit && !crosses(taker, p, limit)) break;
      Qty avail = 0;
      for (auto i = book_.head(ms, p); i != kNil; i = book_.node(i).next) {
        const OrderNode& n = book_.node(i);
        if ((mask & cls_bit(n.cls)) && n.owner != owner) avail += n.qty;
      }
      if (avail > 0) {
        const Qty q = std::min(avail, remaining);
        f(p, q);
        remaining -= q;
      }
      p = book_.next_worse(ms, p);
    }
    return qty - remaining;
  }

 private:
  Book& book_;
  InstrumentSpec spec_;
  Stp stp_;
};

}  // namespace mirage
