#include <catch2/catch_approx.hpp>
#include <catch2/catch_test_macros.hpp>
#include <cmath>
#include <cstring>
#include <thread>

#include "helpers.hpp"
#include "mirage/hawkes.hpp"
#include "mirage/models.hpp"
#include "mirage/recorder.hpp"

using namespace mirage;
using Catch::Approx;

TEST_CASE("latency: static vs lognormal jitter", "[models]") {
  LatencyConfig c;
  c.model = 0;
  c.submit_us = 1500;
  LatencyModel s(c, Pcg64(1, 1));
  REQUIRE(s.submit() == 1'500'000);
  c.model = 1;
  c.sigma = 0.5;
  LatencyModel j(c, Pcg64(1, 1));
  double logsum = 0;
  for (int i = 0; i < 20000; ++i) logsum += std::log(static_cast<double>(j.submit()));
  REQUIRE(std::exp(logsum / 20000) == Approx(1'500'000).epsilon(0.02));  // median preserved
}

TEST_CASE("fee tiers are selected by volume", "[models]") {
  FeeConfig c;
  c.tiers = {FeeTier{0, 2.0, 5.0}, FeeTier{1e7, 1.6, 4.0}, FeeTier{1e8, 1.2, 3.5}};
  c.volume_30d = 5e7;
  FeeModel f(c);
  REQUIRE(f.tier().maker_bps == 1.6);
  REQUIRE(f.fee(10000, true) == Approx(1.6));
  REQUIRE(f.fee(10000, false) == Approx(4.0));
}

TEST_CASE("propagator kernel decays as a power law and signs add", "[models]") {
  ImpactConfig c;
  c.g0_ticks = 2.0;
  c.tau0_s = 1.0;
  c.beta = 0.5;
  c.delta = 1.0;
  c.vbar_lots = 100;
  PropagatorImpact p(c);
  p.record(0, +1, 100);
  REQUIRE(p.at(0) == Approx(2.0));
  REQUIRE(p.at(3'000'000'000) == Approx(2.0 * std::pow(4.0, -0.5)));
  p.record(0, -1, 100);
  REQUIRE(p.at(1'000'000'000) == Approx(0.0).margin(1e-12));
}

TEST_CASE("depletion ledger decays and shifts", "[models]") {
  DepletionLedger d(2.0);
  d.add(Side::Sell, 100, 10.0, 0);
  REQUIRE(d.get(Side::Sell, 100, 0) == Approx(10.0));
  REQUIRE(d.get(Side::Sell, 100, 2'000'000'000) == Approx(10.0 * std::exp(-1.0)));
  REQUIRE(d.within(Side::Sell, 101, 0) == Approx(10.0));
  REQUIRE(d.within(Side::Sell, 99, 0) == Approx(0.0));
  d.shift(3);
  REQUIRE(d.get(Side::Sell, 103, 0) == Approx(10.0));
  d.prune(100'000'000'000);
  REQUIRE(d.empty());
}

TEST_CASE("cancel allocation models", "[models]") {
  Pcg64 r(5, 5);
  QueueConfig pro{0, 0.5}, front{1, 0.8}, back{2, 0.8};
  REQUIRE(cancel_share_ahead(pro, 30, 70, r) == Approx(0.3));
  double sf = 0, sb = 0;
  for (int i = 0; i < 10000; ++i) {
    sf += cancel_share_ahead(front, 30, 70, r);
    sb += cancel_share_ahead(back, 30, 70, r);
  }
  REQUIRE(sf / 10000 > 0.3);
  REQUIRE(sb / 10000 < 0.3);
  REQUIRE(cancel_share_ahead(pro, 0, 0, r) == 0.0);
}

TEST_CASE("BLAKE3 matches the reference test vector", "[recorder]") {
  // BLAKE3("") reference digest
  REQUIRE(blake3_hex("", 0) == "af1349b9f5f9a1a6a0404dea36dcc9499bcb25c9adc112b7cc9a93cae41f3262");
}

// ---------------------------------------------------------------- Hawkes
namespace {
std::vector<double> simulate_times(int n, std::vector<std::int32_t>& types) {
  Pcg64 r(9, 9);
  std::vector<double> t;
  double x = 0;
  for (int i = 0; i < n; ++i) {
    x += r.exponential(3.0) * (r.bernoulli(0.3) ? 0.05 : 1.0);
    t.push_back(x);
    types.push_back(static_cast<std::int32_t>(r.below(2)));
  }
  return t;
}
}  // namespace

TEST_CASE("Hawkes analytical gradient matches finite differences", "[hawkes]") {
  std::vector<std::int32_t> k;
  const auto t = simulate_times(400, k);
  const int D = 2;
  const double T = t.back() + 0.5;
  std::vector<double> mu{0.8, 1.1}, al{0.2, 0.1, 0.05, 0.3}, be{2.0, 5.0};
  const auto ev = hawkes_loglik(t.data(), k.data(), t.size(), D, T, mu.data(), al.data(), be.data(), true);
  const double h = 1e-6;
  auto ll = [&](std::vector<double>& m, std::vector<double>& a, std::vector<double>& b) {
    return hawkes_loglik(t.data(), k.data(), t.size(), D, T, m.data(), a.data(), b.data(), false).loglik;
  };
  for (int i = 0; i < D; ++i) {
    auto m1 = mu, m2 = mu;
    m1[i] += h;
    m2[i] -= h;
    REQUIRE(ev.g_mu[i] == Approx((ll(m1, al, be) - ll(m2, al, be)) / (2 * h)).epsilon(1e-4));
    auto b1 = be, b2 = be;
    b1[i] += h;
    b2[i] -= h;
    REQUIRE(ev.g_beta[i] == Approx((ll(mu, al, b1) - ll(mu, al, b2)) / (2 * h)).epsilon(1e-4));
  }
  for (int ij = 0; ij < D * D; ++ij) {
    auto a1 = al, a2 = al;
    a1[ij] += h;
    a2[ij] -= h;
    REQUIRE(ev.g_alpha[ij] == Approx((ll(mu, a1, be) - ll(mu, a2, be)) / (2 * h)).epsilon(1e-4));
  }
}

TEST_CASE("Hawkes residuals of a Poisson process are Exp(1)", "[hawkes]") {
  Pcg64 r(3, 3);
  std::vector<double> t;
  std::vector<std::int32_t> k;
  double x = 0;
  for (int i = 0; i < 20000; ++i) {
    x += r.exponential(2.0);
    t.push_back(x);
    k.push_back(0);
  }
  double mu = 2.0, al = 0.0, be = 1.0;
  const auto res = hawkes_residuals(t.data(), k.data(), t.size(), 1, &mu, &al, &be);
  double s = 0;
  for (double v : res[0]) s += v;
  REQUIRE(s / static_cast<double>(res[0].size()) == Approx(1.0).epsilon(0.03));
}

TEST_CASE("independent simulations on parallel threads are identical (no shared state)", "[threads]") {
  auto one = []() {
    SimConfig c = mirage::test::base_config(1.0, 17);
    Simulation sim(c);
    sim.load_history(mirage::test::synthetic_history(21, 1500));
    sim.start(1'000'000'000'000);
    sim.run_until(1'000'000'000'000 + 60'000'000'000);
    return sim.full_hash();
  };
  std::string a, b, c;
  std::thread t1([&] { a = one(); });
  std::thread t2([&] { b = one(); });
  std::thread t3([&] { c = one(); });
  t1.join();
  t2.join();
  t3.join();
  REQUIRE(a == b);
  REQUIRE(b == c);
}
