#include "mirage/matching.hpp"

namespace mirage {

Reject Matcher::validate(const OrderRequest& o) const {
  if (o.qty <= 0) return Reject::BadQty;
  if (spec_.lot_multiple > 1 && o.qty % spec_.lot_multiple != 0) return Reject::BadQty;
  if (o.type != OrdType::Market) {
    if (o.px <= 0) return Reject::BadPrice;
    if (spec_.tick_multiple > 1 && o.px % spec_.tick_multiple != 0) return Reject::BadTick;
  }
  return Reject::None;
}

Qty Matcher::fillable(Side taker, Px limit, bool has_limit, OwnerId owner, std::uint32_t mask,
                      Qty cap) const {
  const Side ms = opposite(taker);
  Qty got = 0;
  for (Px p = book_.best(ms); p != kNoPx && got < cap; p = book_.next_worse(ms, p)) {
    if (has_limit && !crosses(taker, p, limit)) break;
    for (auto i = book_.head(ms, p); i != kNil && got < cap; i = book_.node(i).next) {
      const OrderNode& n = book_.node(i);
      if (!(mask & cls_bit(n.cls))) continue;
      if (stp_ != Stp::None && n.owner == owner) {
        if (stp_ == Stp::CancelTaker) return got;  // matching would stop here
        continue;
      }
      got += n.qty;
    }
  }
  return std::min(got, cap);
}

}  // namespace mirage
