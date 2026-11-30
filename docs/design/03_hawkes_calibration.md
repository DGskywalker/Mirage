# Design note 03 — Hawkes calibration

## Model

A D = 4 dimensional linear Hawkes process over the event types

`0: buy market order, 1: sell market order, 2: limit order (touch size increase), 3: cancel (touch size decrease without trade)`

with intensity

    λ_i(t) = μ_i + Σ_j Σ_{t_k^j < t} α_ij β_i exp(−β_i (t − t_k^j))

The kernel is normalised so that `α_ij` is the expected number of type-i children of one
type-j event; the **branching matrix** is `α` and the **branching ratio** is its spectral
radius (stationarity requires < 1). One decay `β_i` per target dimension keeps the number of
parameters at `D + D² + D = 24`.

Market orders come from aggTrades (sign from `is_buyer_maker`). Limit and cancel events are
inferred from bookTicker touch-size changes at an unchanged touch price. That is a proxy:
it misses activity away from the touch and nets simultaneous add/cancel within one update.
The proxy is documented in the fidelity report.

## Likelihood and gradient

    log L = Σ_i [ Σ_{k ∈ i} log λ_i(t_k) − μ_i T − Σ_j α_ij Σ_{s ∈ j} (1 − e^{−β_i (T − s)}) ]

`λ_i` is evaluated with the O(N·D²) recursion `R_ij(k) = e^{−β_i Δt} (R_ij(k−1) + 1[k−1 ∈ j])`.
The analytical gradient uses the companion recursion for `∂R_ij/∂β_i`
(`S_ij(k) = e^{−β_i Δt}(S_ij(k−1) − Δt (R_ij(k−1) + 1[k−1∈j]))`). Both run in C++
(`core/src/hawkes.cpp`) and are exposed to Python; a pure-NumPy reference implementation is
used in the tests to check value and gradient (finite differences) on small samples.

Optimisation: SciPy `L-BFGS-B` on the log-parameters (positivity), several deterministic
starts, best likelihood wins. The data are millisecond-stamped, so ties are broken with a
seeded uniform jitter inside the millisecond (recorded in the calibration manifest).
Calibration uses a fixed number of busy windows sampled from the training days, so cost is
bounded.

## Goodness of fit

Time-rescaling theorem: the compensator increments `Λ_i(t_k) − Λ_i(t_{k−1})` between
consecutive type-i events are i.i.d. Exp(1) under a correct model. We report the QQ plot
against Exp(1) and the KS statistic per dimension. A Poisson fit (`α = 0`) is reported
alongside as a baseline so the improvement is visible.

## Outputs

`artifacts/calibration/hawkes.json`: `μ, α, β`, branching ratio, log-likelihood (Hawkes and
Poisson), KS statistics, QQ quantiles, number of events, seed, and the BLAKE3 hash of the
data partitions it was fitted on.
