# Design note 04 — Determinism

**Goal:** one master seed fixes every random draw and every event ordering. The same seed,
config, data and binary produce a bit-identical event log, verified by hashing it.

## Mechanisms

1. **Single-threaded kernel.** One thread processes all events. Parallelism exists only
   *across* independent runs (separate processes), never inside one.
2. **Total event order.** The event heap is ordered by `(timestamp, sequence)`, where the
   sequence number is a kernel-wide counter assigned at scheduling time. No pointer, hash-map
   iteration or allocation address ever influences order. Historical events carry their own
   archive order (`update_id`, `agg_trade_id`) into the normalised `seq` column. When a trade
   and a quote share a millisecond, the trade goes first, because the quote reflects the post-trade
   state.
3. **RNG tree.** Each component gets its own PCG64 stream (128-bit LCG, XSL-RR output),
   seeded by `SplitMix64(master_seed ⊕ FNV1a(component_label))`. Adding a component never shifts
   another component's stream. Distributions (uniform, exponential, normal via Box–Muller,
   lognormal) are implemented in-repo because `std::*_distribution` output is
   implementation-defined across standard libraries.
4. **Integer book.** Prices and sizes are integers. Floating point appears only in model
   computations (agents, impact). These are evaluated in a fixed order.
5. **Event-log hashing.** The recorder serialises every bus message to a fixed little-endian
   binary record and streams it into BLAKE3 (vendored portable C implementation, no
   CPU-dependent dispatch). Two hashes are produced:
   * `full_hash`: everything (our orders, fills, rejects, agent orders, market events).
   * `market_hash`: the public market only (historical events as applied plus resulting
     L1 excluding our own orders, and public prints). This is the hash used for the ρ = 0
     equivalence test.
6. **Manifest.** Every run writes `manifest.json`: seed, config hash (BLAKE3 of canonical JSON),
   data hash (BLAKE3 over the partition files used), git SHA, compiler id/version, build type,
   platform, and both log hashes. `mirage replay <manifest>` re-runs it and compares.

## What is guaranteed

* Same seed + config + data + binary + platform ⇒ identical `full_hash` and `market_hash`.
* Different seed ⇒ different `full_hash` (as long as the run makes any random draw. Every run
  with a strategy or agents does, because of latency jitter).
* ρ = 0 with any strategy ⇒ `market_hash` equal to the pure historical replay.

## What is not guaranteed

* Bit-identity **across platforms/compilers**: `exp`, `log`, `pow` come from the platform
  libm and may differ in the last ulp, which can flip an agent decision. Integer-only paths
  (pure replay, ρ = 0) are expected to match across platforms, but this is not enforced.
* Bit-identity of results that pass through PyTorch training (RL). Training is seeded, but
  BLAS reduction order is not guaranteed. Evaluation of a *saved* policy is deterministic.
