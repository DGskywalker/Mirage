#pragma once
// PCG64 (128-bit LCG state, XSL-RR 128/64 output) plus an RNG *tree*: each component
// derives an independent stream from (master_seed, label) so adding a component never
// perturbs another one's draws. Distributions are implemented here rather than with
// std::*_distribution, whose output is implementation-defined across standard libraries.
#include <cmath>
#include <cstdint>
#include <string_view>

namespace mirage {

inline constexpr std::uint64_t splitmix64(std::uint64_t x) {
  x += 0x9E3779B97F4A7C15ull;
  x = (x ^ (x >> 30)) * 0xBF58476D1CE4E5B9ull;
  x = (x ^ (x >> 27)) * 0x94D049BB133111EBull;
  return x ^ (x >> 31);
}

inline constexpr std::uint64_t fnv1a(std::string_view s) {
  std::uint64_t h = 0xCBF29CE484222325ull;
  for (char c : s) {
    h ^= static_cast<std::uint8_t>(c);
    h *= 0x100000001B3ull;
  }
  return h;
}

class Pcg64 {
 public:
  using u128 = unsigned __int128;
  using result_type = std::uint64_t;

  Pcg64() : Pcg64(0x853C49E6748FEA9Bull, 0xDA3E39CB94B95BDBull) {}
  Pcg64(std::uint64_t seed, std::uint64_t stream) { reseed(seed, stream); }

  void reseed(std::uint64_t seed, std::uint64_t stream) {
    inc_ = ((static_cast<u128>(splitmix64(stream)) << 64) | splitmix64(stream ^ 0x5851F42D4C957F2Dull)) | 1u;
    state_ = 0;
    next();
    state_ += (static_cast<u128>(splitmix64(seed)) << 64) | splitmix64(seed + 1);
    next();
  }

  std::uint64_t next() {
    state_ = state_ * kMul + inc_;
    const auto hi = static_cast<std::uint64_t>(state_ >> 64);
    const auto lo = static_cast<std::uint64_t>(state_);
    const unsigned rot = static_cast<unsigned>(state_ >> 122);
    const std::uint64_t x = hi ^ lo;
    return (x >> rot) | (x << ((64u - rot) & 63u));
  }
  std::uint64_t operator()() { return next(); }
  static constexpr std::uint64_t min() { return 0; }
  static constexpr std::uint64_t max() { return ~0ull; }

  // uniform in [0, 1) with 53 bits
  double uniform() { return static_cast<double>(next() >> 11) * 0x1.0p-53; }
  // uniform in (0, 1]
  double uniform_pos() { return (static_cast<double>(next() >> 11) + 1.0) * 0x1.0p-53; }
  // unbiased integer in [0, n) (Lemire's multiply-shift with rejection)
  std::uint64_t below(std::uint64_t n) {
    if (n <= 1) return 0;
    const u128 m = static_cast<u128>(next()) * n;
    std::uint64_t l = static_cast<std::uint64_t>(m);
    if (l < n) {
      const std::uint64_t t = (0 - n) % n;
      u128 mm = m;
      while (l < t) {
        mm = static_cast<u128>(next()) * n;
        l = static_cast<std::uint64_t>(mm);
      }
      return static_cast<std::uint64_t>(mm >> 64);
    }
    return static_cast<std::uint64_t>(m >> 64);
  }
  bool bernoulli(double p) { return uniform() < p; }
  double exponential(double rate) { return -std::log(uniform_pos()) / rate; }
  double normal() {
    if (has_spare_) {
      has_spare_ = false;
      return spare_;
    }
    const double u1 = uniform_pos();
    const double u2 = uniform();
    const double r = std::sqrt(-2.0 * std::log(u1));
    const double th = 6.283185307179586 * u2;
    spare_ = r * std::sin(th);
    has_spare_ = true;
    return r * std::cos(th);
  }
  double lognormal(double mu, double sigma) { return std::exp(mu + sigma * normal()); }
  // geometric on {0,1,2,...} with success prob p
  std::int64_t geometric(double p) {
    if (p >= 1.0) return 0;
    return static_cast<std::int64_t>(std::floor(std::log(uniform_pos()) / std::log1p(-p)));
  }

 private:
  static constexpr u128 kMul = (static_cast<u128>(0x2360ED051FC65DA4ull) << 64) | 0x4385DF649FCCF645ull;
  u128 state_ = 0;
  u128 inc_ = 1;
  double spare_ = 0.0;
  bool has_spare_ = false;
};

// Derive an independent stream for a named component.
inline Pcg64 derive_rng(std::uint64_t master_seed, std::string_view label) {
  const std::uint64_t h = fnv1a(label);
  return Pcg64(splitmix64(master_seed ^ h), h);
}

}  // namespace mirage
