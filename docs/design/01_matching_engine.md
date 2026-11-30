# Design note 01 — Order book and matching engine

## Representation

* **Prices are integer ticks, quantities integer lots.** For BTCUSDT USD-M futures the
  instrument tick is 0.1 USDT and the lot is 0.001 BTC. No floating point ever touches
  the book or the matcher; this is what makes fills bit-reproducible.
* **Flat level arrays.** Each side owns a `std::vector<Level>` of `N = 2^k` levels indexed
  by `px - base`. A 64-bit occupancy bitmap per side lets the matcher find the next
  non-empty level with `ctz`/`clz` instead of scanning. When a price falls outside
  `[base, base+N)` the book *recentres*: it picks a new base around the incoming price and
  re-threads every resting order (O(N + orders), rare; counted in stats).
* **L3 queues are intrusive doubly-linked lists** of `OrderNode`s stored in one pool
  (`std::vector<OrderNode>` + free list). Nodes hold `prev/next` indices, not pointers, so
  the pool can be reserved once and never reallocates in steady state.
* **O(1) cancel by id**: an open-addressing hash map (`IdMap`, linear probing, tombstones,
  power-of-two capacity, reserved up front) maps `OrderId -> pool index`.
* Each level keeps `total` and `qty_by_class[Hist|Agent|Own]` so reconciliation and
  "L1 excluding own orders" are O(1).
* **L2 / L1 views** are derived: `depth(side, n)` walks the bitmap; `l1()` reads the best
  levels. `l1_excluding(Own)` skips levels whose only liquidity is ours, which is what the
  public market log records.

## Matching

Price-time priority. A taker walks the opposite side from the best level; inside a
level it consumes the FIFO queue from the head. Supported order types:

| type      | behaviour                                                            |
|-----------|----------------------------------------------------------------------|
| Limit     | match up to the limit, rest the remainder                            |
| Market    | match with no limit, never rests; remainder cancelled                |
| IOC       | match up to the limit, remainder cancelled                           |
| FOK       | pre-check: fillable quantity (excluding STP-blocked orders) ≥ qty, else reject without touching the book |
| PostOnly  | reject if it would cross; otherwise rest                             |

**Validation** happens before anything else: `qty > 0`, `qty % lot_multiple == 0`,
`px % tick_multiple == 0` for priced orders, `px > 0`. Rejections are events with a
reason code (`BadQty`, `BadTick`, `WouldCross`, `FokUnfillable`, `DuplicateId`, …).

**Self-trade prevention** compares the owner id of taker and maker. Modes:
`None`, `CancelTaker` (cancel the incoming remainder), `CancelMaker` (cancel the resting
order and keep matching). The historical feed and the strategy are different owners, so
STP only fires for genuine self-crosses.

**Invisible taking** (`peek_take`) walks the book read-only and returns the fills an
order *would* get without mutating anything. This is the naive-backtest assumption used
when ρ = 0 (see note 06).

## Invariants (checked by the fuzzer, `core/fuzz/fuzz_matching.cpp`)

1. After every operation the book is not crossed: `best_bid < best_ask` (when both exist).
2. Quantity is conserved: Σ submitted = Σ resting + 2·Σ filled/2 + Σ cancelled + Σ rejected,
   tracked per order.
3. FIFO: within a level, fills consume orders in strictly increasing arrival sequence.
4. Every fill price is at or better than the taker's limit; makers fill at their own price.
5. Level aggregates (`total`, `qty_by_class`, bitmap bits, counts) equal a recomputation
   from the queues.
6. Every resting order is reachable through the id map and vice versa.

The fuzzer decodes the input bytes as a stream of operations (add of each type, cancel,
reduce, peek), applies them, and checks the invariants after each one. On Linux CI it
links libFuzzer; on Apple clang, which ships no libFuzzer runtime, a standalone driver
feeds seeded pseudo-random inputs to the same `LLVMFuzzerTestOneInput`.
