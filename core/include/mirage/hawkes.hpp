#pragma once
// Multivariate exponential Hawkes log-likelihood with analytical gradient, and the
// time-rescaling residuals. Kernel: phi_ij(t) = alpha_ij * beta_i * exp(-beta_i t).
// See docs/design/03_hawkes_calibration.md.
#include <cstddef>
#include <cstdint>
#include <vector>

namespace mirage {

struct HawkesEval {
  double loglik = 0.0;
  std::vector<double> g_mu;     // D
  std::vector<double> g_alpha;  // D*D row-major (i target, j source)
  std::vector<double> g_beta;   // D
};

// times must be sorted ascending (seconds, relative), types in [0, D).
HawkesEval hawkes_loglik(const double* times, const std::int32_t* types, std::size_t n, int D, double T,
                         const double* mu, const double* alpha, const double* beta, bool with_grad);

// Compensator increments between consecutive events of each type (should be Exp(1)).
std::vector<std::vector<double>> hawkes_residuals(const double* times, const std::int32_t* types,
                                                  std::size_t n, int D, const double* mu, const double* alpha,
                                                  const double* beta);

}  // namespace mirage
