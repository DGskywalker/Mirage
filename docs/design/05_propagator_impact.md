# Design note 05 — Propagator impact

## Model (Bouchaud et al., transient impact model)

The mid price displacement caused by *our* trades is

    I(t) = Σ_{s < t} G(t − s) · ε_s · (v_s / v̄)^δ

with `ε_s = ±1` the sign of our aggressive child order, `v_s` its size, `v̄` the mean
historical trade size, and a power-law kernel

    G(τ) = G0 · (1 + τ/τ0)^(−β).

In the simulation the replayed historical prices are shifted by `round(ρ · I(t) / tick)`
ticks. A shift moves all HIST liquidity; crossing our resting orders on the way fills them
as makers (adverse selection). The shift is recomputed on a fixed 100 ms simulated-time
timer while it is non-negligible, and the kernel sum runs over our (few hundred) fills.

## Calibration (python/mirage/calibrate/propagator.py)

In trade time (one step per aggressive trade, from aggTrades):

* sign autocorrelation `C(ℓ) = E[ε_n ε_{n+ℓ}]`, fitted as `C(ℓ) ≈ c0 ℓ^(−γ)` (long memory);
* response function `R(ℓ) = E[ε_n (m_{n+ℓ} − m_n)]` using the bookTicker mid;
* the discrete TIM identity
  `R(ℓ) = Σ_{0≤n<ℓ} G(ℓ−n) C(n) + Σ_{n>0} [G(ℓ+n) − G(n)] C(n)`
  is solved for `G(1..L)` by non-negative least squares on lags `1..L`, then the power law
  is fitted to `G`.
* Volume exponent `δ`: slope of `log E[ε·Δm | v]` vs `log v` for single trades (next-trade
  horizon). Signed rather than `|Δm|`: the absolute move has a size-independent noise floor
  that biases the slope towards 0.
* The empirical `G` rises for a few trades before decaying (the quote re-centres over
  several prints), so the power law is fitted from the peak lag on; the peak lag is reported.
  `L = 800` trades (~1 min) so the decay is visible.

The trade-time kernel is converted to physical time using the mean trade rate of the
training days (`τ0_seconds = τ0_trades / rate`). The theory predicts `β ≈ (1 − γ)/2` for
diffusive prices. We report both the fitted `β` and `(1 − γ)/2` and do not force them to agree.

## Why it matters for the square-root law

For a metaorder of N equally spaced child orders, peak impact ∝ Σ_{k<N} G(kΔ) ∝ N^(1−β)
for β < 1. The square-root law corresponds to `1 − β ≈ 0.5`. The fidelity suite measures the
exponent of the *whole* simulator (propagator + liquidity depletion + agent reactions) rather
than assuming it.
