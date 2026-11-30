# Design note 07 — L2 approximation

## What the archive offers

Availability is detected at run time (`mirage data fetch` logs it). For BTCUSDT USD-M
futures on data.binance.vision:

* `bookTicker` (every best bid/ask change, ms timestamps): published only up to
  **2024-03-30**. This is why the default date range ends there.
* `bookDepth`: every ~30 s, cumulative depth (base and notional) within ±1 … ±5 % of mid.
* `aggTrades`: every aggressive order, aggregated per price level.
* No full depth-update stream (`depthUpdate` / L2 diffs) is published.

So true L2 is unavailable. The replay book is built as:

1. **Touch (exact):** best bid/ask price and size from bookTicker. A touch update also
   clears any HIST liquidity through the new touch, since no bid can exist above the best bid.
2. **Near-touch profile (empirical, 1 … K ticks):** estimated from bookTicker transitions.
   When the touch retreats by exactly k ticks, levels 1 … k−1 behind it were empty and the
   revealed size is the size that sat k ticks behind. Averaging over a day gives the
   occupancy probability `p(k)` and the mean size `q̄(k)`. The expected size `p(k)·q̄(k)` is used.
3. **Far field (power law, K … D ticks):** `q(k) = c·k^a`, with `a` from the ratio of
   cumulative depth in the 1 % and 2 % bands (`D2/D1 = 2^(1+a)`) and `c` set so the
   profile integrates to the 1 % band depth.
4. **Time variation:** at each bookDepth snapshot the whole profile is rescaled by that
   snapshot's 1 % depth relative to the day's mean, and written as a `BookSnapshot`
   (D levels per side, relative to the touch at that instant).

Between snapshots the deep levels stay on a fixed price grid. Trades that walk the book
consume them; the next snapshot restores them.

## Known limitations

* Depth beyond the touch is an *expected* profile, not the realised one. Resting walls and gaps are
  smoothed out.
* Near-touch sizes are estimated from touch transitions, which biases toward levels that
  were about to become the touch.
* Updates within one millisecond are kept in archive order, but their exact relative timing
  to trades in the same millisecond is unknown (trade-first convention).

Every artifact derived from this book is labelled **L2-APPROX** in the data-quality page.
