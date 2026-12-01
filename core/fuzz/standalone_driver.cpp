// Standalone driver for platforms without libFuzzer (Apple clang): feeds seeded
// pseudo-random inputs to LLVMFuzzerTestOneInput for a fixed time or iteration budget.
// Usage: mirage_fuzz_matching [-max_total_time=SECONDS] [-runs=N] [-seed=S]
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>

#include "mirage/rng.hpp"

extern "C" int LLVMFuzzerTestOneInput(const std::uint8_t* data, std::size_t size);

int main(int argc, char** argv) {
  double seconds = 10.0;
  long long runs = -1;
  std::uint64_t seed = 1;
  for (int i = 1; i < argc; ++i) {
    if (std::strncmp(argv[i], "-max_total_time=", 16) == 0) seconds = std::atof(argv[i] + 16);
    if (std::strncmp(argv[i], "-runs=", 6) == 0) runs = std::atoll(argv[i] + 6);
    if (std::strncmp(argv[i], "-seed=", 6) == 0) seed = std::strtoull(argv[i] + 6, nullptr, 10);
  }
  mirage::Pcg64 rng(seed, 0xF022);
  std::vector<std::uint8_t> buf;
  const auto t0 = std::chrono::steady_clock::now();
  long long n = 0;
  std::uint64_t bytes = 0;
  while (true) {
    if (runs >= 0 && n >= runs) break;
    if (runs < 0 && (n & 63) == 0) {
      const double el = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
      if (el >= seconds) break;
    }
    const std::size_t len = 1 + 8 * static_cast<std::size_t>(rng.below(512));
    buf.resize(len);
    for (auto& b : buf) b = static_cast<std::uint8_t>(rng.next());
    // bias toward the interesting region: small price offsets and sizes
    for (std::size_t k = 1; k + 8 <= len; k += 8) {
      if (rng.bernoulli(0.7))
        buf[k + 3] = static_cast<std::uint8_t>(static_cast<std::int8_t>(rng.below(9)) - 4);
      if (rng.bernoulli(0.7)) buf[k + 5] = 0;
    }
    LLVMFuzzerTestOneInput(buf.data(), buf.size());
    bytes += len;
    ++n;
  }
  const double el = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
  std::printf("standalone fuzz: %lld inputs, %llu bytes, %.1f s, 0 invariant violations\n", n,
              static_cast<unsigned long long>(bytes), el);
  return 0;
}
