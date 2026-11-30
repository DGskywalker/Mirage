# PROGRESS

Status as of the end of session 1 (usage limit reached mid-build).

| # | Milestone | Status | Verified |
|---|-----------|--------|----------|
| 1 | Scaffold (CMake presets, pybind11, pyproject, pre-commit, design notes) | done (CI workflow, Dockerfile and Makefile **not yet written**) | release/asan/tsan presets build on macOS arm64 |
| 2 | Data: downloader, availability detection, checksums, normaliser, integrity, L2 approx | done | 9/9 files SHA256-verified; 3 days normalised; 10,658 wrong-side trades quarantined; 0 gaps > 5 s |
| 3 | C++ kernel, RNG tree, bus | done | Catch2 |
| 4 | L3 book, L2/L1 views, queue position | done | Catch2 |
| 5 | Matching engine, all order types, STP, fuzzing | done | standalone fuzzer 20 s release + 60 s ASan, 0 violations (no libFuzzer on Apple clang; 10-min Linux libFuzzer run still TODO) |
| 6 | Latency, fees, propagator impact, passive fill model | done | Catch2 |
| 7 | Historical replay, rho=0 market-hash equivalence | done | Catch2 test passes; real 1 h replay: 626k events in 0.134 s, end L1 matches data |
| 8 | Calibration | **in progress**: events.py, hawkes.py written (untested); sizes, propagator, market params, Optuna SMM, run.py TODO | — |
| 9 | Agents + reactive replay | done in C++ (MM A-S, Hawkes momentum, Poisson noise, rho blending) | Catch2 |
| 10 | Fidelity suite | TODO (thresholds pre-registered in docs/design/08) | — |
| 11 | Algos TWAP/VWAP/POV/AC | written; smoke-tested on real data (uncalibrated defaults, numbers not reportable) | — |
| 12 | RL (Gymnasium + PPO) | TODO (`mirage.rl.policy_algo` referenced but missing) | — |
| 13 | Tournament grid, bootstrap CIs, mirage gap | TCA written (tournament/tca.py); grid/stats TODO | — |
| 14 | Risk engine, manifest, `mirage replay` | risk engine done + tested; manifest/replay CLI TODO | — |
| 15–18 | Dashboard, figures, README render, final run | TODO | — |

C++ tests: 37 cases / 412,339 assertions pass in release, ASan+UBSan and TSan.
No Python tests yet (coverage target 85% not met). No CLI (`mirage.cli`) yet.

## Open issues / notes
* Futures bookTicker ends 2024-03-30 on the archive, so the date range is fixed before then.
* Approximated depth is thin (~6 BTC within 100 ticks); ~12% of replayed trade volume in a test hour could not fill against it (dropped at rho=0, tape unaffected).
* Git identity is repo-local and neutral ("Mirage Build"); re-author if desired.
* No numbers from this session are publishable results: calibration has not run.
