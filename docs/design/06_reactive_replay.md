# Design note 06 — Reactive replay and the ρ blend

ρ ∈ [0, 1] is a single dial between a naive backtest (ρ = 0) and a fully reactive market
(ρ = 1). Every coupling between our orders and the market is scaled by ρ:

| mechanism | ρ = 0 | ρ > 0 |
|---|---|---|
| Our aggressive orders | *invisible*: filled by a read-only walk of the book (`peek_take`), nothing removed | matched for real; HIST quantity we take goes into a per-price **depletion ledger** with weight ρ, so reconciliation targets `hist_qty − ρ·D(p)`. The ledger decays with resilience time `τ_r` (calibrated). |
| Our passive fills | trade quantity that filled us is re-applied to HIST behind us | only `(1 − ρ)` of it is re-applied |
| Historical aggressive orders hitting liquidity we consumed | printed as in history | with probability ρ the unfilled remainder is **re-routed** (walks up to `K` further ticks), **delayed** (re-submitted after an Exp(mean δ) delay), or **cancelled**, with configured probabilities; otherwise dropped |
| Propagator impact | none | replayed prices shifted by `round(ρ·I(t))` ticks |
| Synthetic agents (market makers, momentum, noise) | absent (zero intensity, never scheduled) | intensities and quote sizes scaled by ρ |

## The ρ = 0 guarantee

At ρ = 0 no agent event is ever scheduled, no impact timer runs, our aggressive orders never
mutate the book, and the trade quantity that filled our passive orders is re-applied to HIST.
The HIST liquidity, and hence the public market log, is therefore *identical* to a run
with no strategy at all. `core/tests/test_replay.cpp` and `tests/test_determinism.py` assert
`market_hash(ρ=0, strategy) == market_hash(pure replay)`.

## Modes

* `hybrid` (default): historical replay plus the reactive layer, as above.
* `synthetic`: no replay. Agents generate the entire market (noise flow at the calibrated
  Hawkes baseline rates). Used to report how good the agent model is on its own.

## Addendum (session 2): agent intensities and the synthetic fundamental

* **Hybrid mode.** Agents act *on top of* the replayed historical flow, so their activity
  is a fixed share (`calibration.hybrid_agent_share`, default 0.1) of the calibrated
  synthetic ecosystem (noise rates, momentum baseline, market-maker quote size), and is then
  scaled by ρ inside the simulator. Running them at full historical rates would double the
  traded volume.
* **Synthetic mode.** Market makers quote around a latent *fundamental* price, a
  jump-diffusion whose total variance is the empirical `σ²` (USD/√s converted to ticks)
  and whose jump share and rate are found by SMM. Without it nothing in the agent model
  discovers prices: makers centre on a book they define themselves and the mid never moves.
  Informed makers send plain limit orders, so a new quote that crosses a stale quote of
  another participant trades against it (no clamping). The fundamental is advanced lazily
  from its own RNG stream (`"fundamental"`), so runs stay deterministic. It is off in
  hybrid mode, where the replayed book provides price discovery.
* Known limitation, reported in `artifacts/calibration/smm.json`: with several makers and
  a continuous fundamental, stale-quote pick-offs inflate the taker rate and the spread
  relative to the data. The synthetic card is informational and does not gate anything.
