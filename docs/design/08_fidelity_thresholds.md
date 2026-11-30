# Design note 08 — Fidelity thresholds (pre-registered)

These thresholds were written **before** the first fidelity run and must not be loosened
to make a run pass. A change requires a dated entry in the changelog at the bottom
explaining why.

Comparison: simulator (hybrid mode, ρ = 1, agents on, no strategy) vs real data, on the
same held-out window(s). Returns are 1-minute log mid returns.

| fact | statistic | pass | warn | critical |
|---|---|---|---|---|
| Fat tails | excess kurtosis, sim/real ratio; Hill tail index (top 5 %) | ratio ∈ [0.5, 2] and \|Δα\| ≤ 1.0 | ratio ∈ [0.25, 4] | yes |
| Volatility clustering | mean ACF(\|r\|) lags 1–100 (1-min) | both > 0 and \|Δ\| ≤ 0.10 | \|Δ\| ≤ 0.20 | yes |
| No linear autocorrelation | \|ACF(r)\| lags 1–20 | sim mean \|ACF\| ≤ max(0.05, 2·real) | ≤ 0.10 | yes |
| Order-sign long memory | power-law exponent γ of ACF(trade sign) | \|γ_sim − γ_real\| ≤ 0.25 | ≤ 0.5 | no |
| Square-root impact | exponent of metaorder impact vs Q/ADV | ∈ [0.3, 0.7] | ∈ [0.2, 0.85] | no |
| Spread distribution | Wasserstein-1 distance (ticks) | ≤ 0.5 tick | ≤ 1.5 ticks | yes |
| Depth distribution | Wasserstein-1 of touch size / mean real touch size | ≤ 0.25 | ≤ 0.5 | no |
| Intraday seasonality | correlation of hourly volume and volatility profiles | ρ ≥ 0.8 both | ρ ≥ 0.5 | no |

A fact that fails its *warn* band is `fail`. If any **critical** fact fails, the
tournament refuses to run without `--force`, and forced results are stamped `UNCERTIFIED`.

A second, **informational** card is produced for `synthetic` mode (agents only, no
replay). It shows how much of the realism the agent model provides on its own. It does
not gate anything.

## Changelog

* (none)
