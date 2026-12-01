# PROGRESS

Handover at the end of session 3. Every number below comes from the final
`make all PROFILE=small` run on commit `e0f4b34` (empty run cache, 527 s wall on an
Apple M5, 10 cores, 24 GB). Re-run it to regenerate them; `README.md` and the dashboard are
rendered from the same artifacts.

## Status

| # | Milestone | Status | Verified |
|---|-----------|--------|----------|
| 1 | Scaffold, CMake presets, pybind11, pre-commit, design notes | done | CI workflow, multi-stage Dockerfile, Makefile |
| 2 | Data: download, checksums, cleaning, L2 approximation | done | 9/9 files SHA-256 verified; Data Quality page |
| 3–7 | C++ kernel, L3 book, matching, latency/fees/impact, replay | done | 37 Catch2 cases, 412,339 assertions; release, ASan+UBSan, TSan green |
| 8 | Calibration (market, sizes, Hawkes, propagator, SMM) | done | 45 s; Hawkes branching 0.769; propagator β 0.296 (γ 0.563); SMM distance 6.20 |
| 9 | Agents and reactive replay | done | ρ = 0 market-hash equivalence test |
| 10 | Fidelity suite (pre-registered, docs/design/08) | done | **CERTIFIED**: 7/8 facts pass, all critical pass; sqrt-impact fails (exponent 0.880, non-critical) |
| 11 | TWAP / VWAP / POV / Almgren–Chriss | done | impact-aware catch-up (session 3) |
| 12 | RL (Gymnasium env + deterministic PPO, seed sweep) | done | held-out RL − TWAP −6.91 bps [−9.06, −4.80] (36 episodes, seed 5 selected on training-day validation) |
| 13 | Tournament, TCA, paired bootstrap, mirage gap | done | 960 runs in 117 s, stamp CERTIFIED |
| 14 | Manifests, `mirage replay`, determinism | done | 10/10 sampled runs bit-for-bit |
| 15 | Dashboard (Next.js 14, 8 pages, canvas theatre) | done | static build; Lighthouse ≥ 95 perf, 100 a11y, 96 best practices, 100 SEO on every page |
| 16 | Figures, screenshots, Theatre GIF, architecture.png | done | `output/figures/`, `output/dashboard/` |
| 17 | README rendered from artifacts | done | `mirage readme` |
| 18 | Quality gates | done | Python coverage 90.1%, C++ line coverage 91.2%, 10-min libFuzzer (Linux, ASan+UBSan): 837,442 execs, 0 crashes; ruff, mypy, clang-format, eslint, tsc clean |

## Headline results (small profile, held-out 2024-03-29)

Mirage gap = cost(ρ = 1) − cost(ρ = 0), paired, 95% bootstrap CI, cost = Perold IS + completion:

| algo | gap (bps) | 95% CI |
|---|---:|---|
| VWAP | +23.00 | [18.69, 27.57] |
| TWAP | +20.20 | [16.55, 24.16] |
| Almgren–Chriss | +14.14 | [6.70, 21.04] |
| POV | +12.08 | [9.05, 15.37] |
| RL (PPO) | −2.45 | [−2.48, −2.42] |

Performance: BookAddCancel 22.6 ns, MatchAggressive 54.9 ns (SYNTHETIC inputs);
real-data replay 3.29 M events/s (ρ = 0) and 3.28 M events/s (ρ = 1), single core;
tournament 0.52 M events/s per core including the Python algo layer.

## What changed in session 3 (and why)

* **Completion cost metric.** Perold IS alone rewarded leaving the order unfinished (an early
  RL policy filled 44%). Cost now adds half spread + calibrated temporary impact on any
  residual; the RL reward uses the same metric.
* **Hybrid mode added exogenous flow.** The hybrid market traded ~1.55× the real volume
  because noise traders ran on top of the replayed tape and momentum excitation was not
  scaled. Fixed (docs/design/06, session-3 addendum); the hybrid/real volume ratio is now
  0.89 and is shown on the dashboard as an *ungraded* diagnostic. Fidelity thresholds were not
  touched; the card still certifies.
* **Schedule catch-up.** Catch-up IOCs were capped 3 ticks through the touch, so 2%-ADV
  parents fell behind and dumped ~25% into the final sweep. They now cross up to 5 bps.
* **Determinism sampling** replays only manifests from the current code hash; the code hash
  excludes presentation modules.
* Dashboard export rounds to significant digits and strips local paths and host names.

## Known gaps (read before quoting results)

1. **Passive fills carry no impact.** The propagator is driven by our aggressive orders only.
   The RL policy fills ~99% passively at ρ > 0, so its near-zero gap reflects this modelling
   choice, not robustness. Fix: order-flow-imbalance impact from passive fills.
2. **ρ = 0 uses a different passive-fill model.** At ρ = 0 passive orders fill through a
   shadow queue; at ρ > 0 they are matched in the book. Passive fill share jumps from ~6–8% to
   ~70–99% between the two. The gap therefore mixes fill model and reaction. Fix: add a
   ρ = 0⁺ arm (matching on, reaction off) and report the split.
3. **POV cannot finish 2%-ADV parents** at a 15% rate over 30 minutes; its cost is ~97%
   completion charge. The completion charge itself is a model term, not simulated.
4. **Square-root impact fails** (exponent 0.880 vs the ½ law; non-critical).
5. **L2 depth is approximated** and ends 100 levels from the touch.
6. **Synthetic mode fails its card** (depth, fat tails, spread): taker rate and spread are
   too high (SMM distance 6.20). It never gates anything and is labelled SYNTHETIC.
7. **Hot path is not allocation-free:** 5.7e-6 allocations per event in steady state.
8. **Full profile** (`PROFILE=full`) is configured but was not run this session.
9. **No hosted dashboard.** Deployment was cancelled by request (Vercel scripts removed). The
   dashboard runs locally (`make dashboard && make dashboard-serve`); every result, figure and
   screenshot is collected in `output/` (`make output`, index in `output/README.md`).

## Notes

* Futures bookTicker is archived only up to 2024-03-30, which fixes the date range.
* Git identity is repo-local ("Mirage Build").
* The tournament uses a spawn pool; run Python drivers from files, not stdin.
