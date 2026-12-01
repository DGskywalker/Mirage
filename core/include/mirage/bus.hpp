#pragma once
// Minimal typed publish/subscribe bus. Subscriptions are registered at wiring time into a
// fixed-capacity array of (object, thunk) delegates; publishing is a loop of indirect
// calls with no allocation and a deterministic (registration) order.
#include <array>
#include <cstddef>
#include <cstdint>

#include "mirage/types.hpp"

namespace mirage {

template <class T, std::size_t Cap = 8>
class Topic {
 public:
  template <class C, void (C::*M)(const T&)>
  bool subscribe(C* obj) {
    if (n_ >= Cap) return false;
    subs_[n_++] = Sub{obj, [](void* o, const T& m) { (static_cast<C*>(o)->*M)(m); }};
    return true;
  }
  void publish(const T& m) const {
    for (std::size_t i = 0; i < n_; ++i) subs_[i].fn(subs_[i].obj, m);
  }
  std::size_t subscribers() const { return n_; }

 private:
  struct Sub {
    void* obj;
    void (*fn)(void*, const T&);
  };
  std::array<Sub, Cap> subs_{};
  std::size_t n_ = 0;
};

// ---- message types
struct TradeMsg {  // every fill in the book (public print)
  Fill fill;
};
struct TopMsg {  // L1 excluding own orders changed
  Ts ts;
  L1 l1;
};
enum class OrderEv : std::uint8_t { Submitted = 0, Accepted, Rejected, Cancelled, Expired, Done };
struct OrderMsg {  // lifecycle of own orders
  Ts ts;
  OrderId id;
  OrderEv ev;
  Reject reason;
  Side side;
  OrdType type;
  Px px;
  Qty qty;
};
struct OwnFillMsg {
  Fill fill;
  bool maker;      // our order was the passive side
  bool invisible;  // naive (rho = 0) fill that did not consume book liquidity
  double fee;      // quote currency
};
enum class HistKind : std::uint8_t { Top = 0, Trade = 1, Snapshot = 2, DelayedTrade = 3 };
struct HistMsg {  // a historical event as applied (after impact shift)
  Ts ts;
  HistKind kind;
  Side side;
  Px px;
  Qty qty;
  L1 after;  // L1 excluding own orders, after applying
};
struct AgentOrderMsg {
  Ts ts;
  OwnerId owner;
  OrderId id;
  Side side;
  OrdType type;
  Px px;
  Qty qty;
  bool cancel;
};

struct Bus {
  Topic<TradeMsg> trades;
  Topic<TopMsg> top;
  Topic<OrderMsg> orders;
  Topic<OwnFillMsg> own_fills;
  Topic<HistMsg> hist;
  Topic<AgentOrderMsg> agent_orders;
};

}  // namespace mirage
