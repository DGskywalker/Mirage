// Google Benchmark suites: book add/cancel, matching, full replay, and heap allocations
// per event on the hot path. Benchmark inputs are SYNTHETIC event streams (generated
// in-process); real-data replay throughput is measured separately by `mirage bench-replay`.
#include <benchmark/benchmark.h>

#include <atomic>
#include <cstdlib>
#include <new>

#include "../tests/helpers.hpp"
#include "mirage/matching.hpp"
#include "mirage/simulation.hpp"

// ---- global allocation counter
static std::atomic<std::uint64_t> g_allocs{0};
void* operator new(std::size_t n) {
  g_allocs.fetch_add(1, std::memory_order_relaxed);
  if (void* p = std::malloc(n ? n : 1)) return p;
  throw std::bad_alloc();
}
void* operator new[](std::size_t n) {
  g_allocs.fetch_add(1, std::memory_order_relaxed);
  if (void* p = std::malloc(n ? n : 1)) return p;
  throw std::bad_alloc();
}
void operator delete(void* p) noexcept { std::free(p); }
void operator delete[](void* p) noexcept { std::free(p); }
void operator delete(void* p, std::size_t) noexcept { std::free(p); }
void operator delete[](void* p, std::size_t) noexcept { std::free(p); }

using namespace mirage;

namespace {
struct Sink {
  std::uint64_t n = 0;
  void on_fill(const Fill& f) { n += static_cast<std::uint64_t>(f.qty); }
  void on_maker_removed(const OrderNode&, Reject) {}
};
}  // namespace

static void BM_BookAddCancel(benchmark::State& st) {
  Book b(17, 1 << 16);
  Pcg64 r(1, 1);
  std::vector<OrderId> ids(4096);
  OrderId next = 1;
  for (auto& id : ids) {
    id = next++;
    b.add(id, r.bernoulli(0.5) ? Side::Buy : Side::Sell, 700000 + static_cast<Px>(r.below(200)) - 100, 10, 1,
          OwnerClass::Hist, 0);
  }
  std::size_t k = 0;
  for (auto _ : st) {
    b.cancel(ids[k]);
    const Side s = (k & 1) ? Side::Sell : Side::Buy;
    const Px px =
        s == Side::Buy ? 699900 + static_cast<Px>(r.below(100)) : 700001 + static_cast<Px>(r.below(100));
    ids[k] = next++;
    b.add(ids[k], s, px, 10, 1, OwnerClass::Hist, 0);
    k = (k + 1) & 4095;
  }
  st.SetItemsProcessed(st.iterations() * 2);
}
BENCHMARK(BM_BookAddCancel);

static void BM_MatchAggressive(benchmark::State& st) {
  Book b(17, 1 << 16);
  Matcher m(b, InstrumentSpec{}, Stp::CancelTaker);
  Sink s;
  OrderId next = 1;
  for (int i = 0; i < 50; ++i) {
    b.add(next++, Side::Sell, 700001 + i, 100, 0, OwnerClass::Hist, 0);
    b.add(next++, Side::Buy, 700000 - i, 100, 0, OwnerClass::Hist, 0);
  }
  bool buy = true;
  for (auto _ : st) {
    const Side side = buy ? Side::Buy : Side::Sell;
    m.submit(OrderRequest{next++, 7, OwnerClass::Agent, side, OrdType::IOC, buy ? 700010 : 699990, 150, 0},
             s);
    // replenish what was taken at the touch
    const Side ms = opposite(side);
    while (b.level_qty(ms, buy ? 700001 : 700000) < 100)
      b.add(next++, ms, buy ? 700001 : 700000, 100, 0, OwnerClass::Hist, 0);
    if (b.level_qty(ms, buy ? 700002 : 699999) < 100)
      b.add(next++, ms, buy ? 700002 : 699999, 100, 0, OwnerClass::Hist, 0);
    buy = !buy;
  }
  st.SetItemsProcessed(st.iterations());
  benchmark::DoNotOptimize(s.n);
}
BENCHMARK(BM_MatchAggressive);

static void BM_ReplayPure(benchmark::State& st) {
  const auto h = mirage::test::synthetic_history(3, static_cast<int>(st.range(0)));
  std::uint64_t events = 0;
  for (auto _ : st) {
    SimConfig c;
    c.rho = 0.0;
    c.record_mids = false;
    c.record_prints = false;
    Simulation sim(c);
    sim.load_history(h);
    sim.start(h.ts.front());
    sim.run_until(h.ts.back() + 1);
    events += sim.events_processed();
  }
  st.counters["events_per_sec"] =
      benchmark::Counter(static_cast<double>(events), benchmark::Counter::kIsRate);
}
BENCHMARK(BM_ReplayPure)->Arg(200000)->Unit(benchmark::kMillisecond);

static void BM_ReplayReactive(benchmark::State& st) {
  const auto h = mirage::test::synthetic_history(3, static_cast<int>(st.range(0)));
  std::uint64_t events = 0;
  for (auto _ : st) {
    SimConfig c = mirage::test::base_config(1.0, 5);
    c.record_mids = false;
    c.record_prints = false;
    Simulation sim(c);
    sim.load_history(h);
    sim.start(h.ts.front());
    sim.run_until(h.ts.back() + 1);
    events += sim.events_processed();
  }
  st.counters["events_per_sec"] =
      benchmark::Counter(static_cast<double>(events), benchmark::Counter::kIsRate);
}
BENCHMARK(BM_ReplayReactive)->Arg(200000)->Unit(benchmark::kMillisecond);

// Heap allocations per processed event once the simulation has warmed up.
static void BM_HotPathAllocations(benchmark::State& st) {
  const auto h = mirage::test::synthetic_history(4, 400000);
  double per_event = 0.0;
  std::uint64_t steady_events = 0, steady_allocs = 0;
  for (auto _ : st) {
    SimConfig c;
    c.rho = 0.0;
    c.record_mids = false;
    c.record_prints = false;
    Simulation sim(c);
    sim.load_history(h);
    sim.start(h.ts.front());
    const Ts mid = h.ts[h.ts.size() / 4];
    sim.run_until(mid);  // warm-up: pools and heaps reach steady-state size
    const auto a0 = g_allocs.load();
    const auto e0 = sim.events_processed();
    sim.run_until(h.ts.back() + 1);
    steady_allocs = g_allocs.load() - a0;
    steady_events = sim.events_processed() - e0;
    per_event = static_cast<double>(steady_allocs) / static_cast<double>(steady_events);
  }
  st.counters["allocs_per_event"] = per_event;
  st.counters["steady_events"] = static_cast<double>(steady_events);
  st.counters["steady_allocs"] = static_cast<double>(steady_allocs);
}
BENCHMARK(BM_HotPathAllocations)->Iterations(1)->Unit(benchmark::kMillisecond);

BENCHMARK_MAIN();
