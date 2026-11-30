#pragma once
// Core value types. Prices are integer ticks, quantities integer lots, time is
// simulated nanoseconds. No floating point is used for book state.
#include <cstdint>
#include <limits>

namespace mirage {

using Ts = std::int64_t;       // nanoseconds since epoch (simulated)
using Px = std::int64_t;       // price in ticks
using Qty = std::int64_t;      // quantity in lots
using OrderId = std::uint64_t;
using OwnerId = std::uint32_t;

inline constexpr Px kNoPx = std::numeric_limits<Px>::min();
inline constexpr std::uint32_t kNil = 0xFFFFFFFFu;

enum class Side : std::uint8_t { Buy = 0, Sell = 1 };
inline constexpr Side opposite(Side s) { return s == Side::Buy ? Side::Sell : Side::Buy; }
inline constexpr int sgn(Side s) { return s == Side::Buy ? 1 : -1; }

// Who owns liquidity. HIST = replayed historical liquidity, AGENT = synthetic agents,
// OWN = the strategy under test.
enum class OwnerClass : std::uint8_t { Hist = 0, Agent = 1, Own = 2 };
inline constexpr int kNumClasses = 3;
inline constexpr std::uint32_t kMaskHist = 1u << 0;
inline constexpr std::uint32_t kMaskAgent = 1u << 1;
inline constexpr std::uint32_t kMaskOwn = 1u << 2;
inline constexpr std::uint32_t kMaskAll = kMaskHist | kMaskAgent | kMaskOwn;
inline constexpr std::uint32_t cls_bit(OwnerClass c) { return 1u << static_cast<unsigned>(c); }

inline constexpr OwnerId kHistOwner = 0;
inline constexpr OwnerId kOwnOwner = 1;
inline constexpr OwnerId kFirstAgentOwner = 2;

enum class OrdType : std::uint8_t { Limit = 0, Market = 1, IOC = 2, FOK = 3, PostOnly = 4 };

enum class Stp : std::uint8_t { None = 0, CancelTaker = 1, CancelMaker = 2 };

enum class Reject : std::uint8_t {
  None = 0,
  BadQty,
  BadTick,
  BadPrice,
  WouldCross,
  FokUnfillable,
  DuplicateId,
  UnknownId,
  RiskMaxQty,
  RiskMaxNotional,
  RiskPosition,
  RiskPriceBand,
  RiskThrottle,
  RiskKillSwitch,
  NoLiquidity,
  StpCancel,
};

const char* reject_name(Reject r);

struct InstrumentSpec {
  double tick_size = 0.1;    // quote currency per tick
  double lot_size = 0.001;   // base currency per lot
  std::int64_t tick_multiple = 1;  // valid prices are multiples of this many ticks
  std::int64_t lot_multiple = 1;   // valid sizes are multiples of this many lots
};

struct Fill {
  Ts ts = 0;
  OrderId taker_id = 0;
  OrderId maker_id = 0;
  OwnerId taker_owner = 0;
  OwnerId maker_owner = 0;
  Px px = 0;
  Qty qty = 0;
  Qty maker_remaining = 0;
  Side taker_side = Side::Buy;
  OwnerClass taker_cls = OwnerClass::Hist;
  OwnerClass maker_cls = OwnerClass::Hist;
};

struct L1 {
  Px bid = kNoPx;
  Qty bid_qty = 0;
  Px ask = kNoPx;
  Qty ask_qty = 0;
  bool valid() const { return bid != kNoPx && ask != kNoPx; }
  // mid in half-ticks (integer, exact)
  std::int64_t mid2() const { return bid + ask; }
};

}  // namespace mirage
