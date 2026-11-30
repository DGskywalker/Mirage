# Design note 02 — Queue position and the passive fill model

The historical data has no order ids (it is L1 ticks plus coarse depth), so the book holds
historical liquidity as **owner = HIST** L3 orders. That is enough to model queue position
honestly:

* **Joining.** When historical size at a level *increases*, the increase is appended as a
  new HIST order at the *back* of the queue. Our order, placed earlier, therefore stays
  ahead of liquidity that arrived after it, which is the FIFO property real queues have.
* **Trades consume from the front.** A historical trade is replayed as an aggressive IOC
  order limited at the printed price. It consumes HIST orders ahead of us first, then us,
  then HIST behind us. We are filled only when the volume traded at our level exceeds the
  quantity ahead of us, not when the price merely touches our limit ("touch = fill" is
  explicitly not used).
* **Cancels are allocated by a model.** When historical size at a level *decreases* without
  a trade, we do not know whose orders were cancelled. Let `A` be the HIST quantity ahead of
  our first order at that level and `B` the HIST quantity behind it, and `Δ` the decrease.
  The share taken from `A` is

  | model         | share from ahead                                     |
  |---------------|------------------------------------------------------|
  | `pro_rata`    | `A / (A + B)`                                         |
  | `front_biased`| `s + bias·(1 − s)·u`, with `s = A/(A+B)` and `u ~ U(0,1)` |
  | `back_biased` | `s·(1 − bias·u)`                                       |

  The draw uses the replay component's own seeded RNG stream. Inside the ahead (or behind)
  set, quantity is removed from the order nearest to us first. With no own order at the
  level, the decrease is taken from the back (LIFO). This is deterministic for a given seed.
* **Naive vs reactive accounting.** When ρ = 0 the quantity of a historical trade that fills
  us is *re-applied* to the HIST orders behind us, so the HIST state is exactly what it would
  have been had we never existed (invisible-order backtest). When ρ > 0 only a share
  `(1 − ρ)` of it is re-applied: at ρ = 1 our fill genuinely displaces other participants.

Queue position is exposed to strategies and to the RL observation as `ahead_qty` and
`ahead_qty / level_total`.
