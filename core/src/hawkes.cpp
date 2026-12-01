#include "mirage/hawkes.hpp"

#include <cmath>

namespace mirage {

HawkesEval hawkes_loglik(const double* t, const std::int32_t* k, std::size_t n, int D, double T,
                         const double* mu, const double* alpha, const double* beta, bool with_grad) {
  const auto DD = static_cast<std::size_t>(D) * static_cast<std::size_t>(D);
  HawkesEval out;
  out.g_mu.assign(static_cast<std::size_t>(D), 0.0);
  out.g_alpha.assign(DD, 0.0);
  out.g_beta.assign(static_cast<std::size_t>(D), 0.0);
  std::vector<double> R(DD, 0.0), S(DD, 0.0);
  double ll = 0.0;
  double prev_t = n ? t[0] : 0.0;
  int prev_k = -1;
  for (std::size_t m = 0; m < n; ++m) {
    const double dt = t[m] - prev_t;
    for (int i = 0; i < D; ++i) {
      const double e = std::exp(-beta[i] * dt);
      for (int j = 0; j < D; ++j) {
        const std::size_t ij = static_cast<std::size_t>(i * D + j);
        const double x = R[ij] + (prev_k == j ? 1.0 : 0.0);
        if (with_grad) S[ij] = e * (S[ij] - dt * x);
        R[ij] = e * x;
      }
    }
    const int i = k[m];
    double lam = mu[i];
    for (int j = 0; j < D; ++j) lam += alpha[i * D + j] * beta[i] * R[static_cast<std::size_t>(i * D + j)];
    if (lam <= 0) lam = 1e-300;
    ll += std::log(lam);
    if (with_grad) {
      const double inv = 1.0 / lam;
      out.g_mu[static_cast<std::size_t>(i)] += inv;
      double gb = 0.0;
      for (int j = 0; j < D; ++j) {
        const std::size_t ij = static_cast<std::size_t>(i * D + j);
        out.g_alpha[ij] += beta[i] * R[ij] * inv;
        gb += alpha[ij] * (R[ij] + beta[i] * S[ij]);
      }
      out.g_beta[static_cast<std::size_t>(i)] += gb * inv;
    }
    prev_t = t[m];
    prev_k = i;
  }
  // compensator over [t0, T]
  const double t0 = n ? t[0] : 0.0;
  for (int i = 0; i < D; ++i) {
    ll -= mu[i] * (T - t0);
    if (with_grad) out.g_mu[static_cast<std::size_t>(i)] -= (T - t0);
  }
  for (std::size_t m = 0; m < n; ++m) {
    const int j = k[m];
    const double tau = T - t[m];
    for (int i = 0; i < D; ++i) {
      const double e = std::exp(-beta[i] * tau);
      const std::size_t ij = static_cast<std::size_t>(i * D + j);
      ll -= alpha[ij] * (1.0 - e);
      if (with_grad) {
        out.g_alpha[ij] -= (1.0 - e);
        out.g_beta[static_cast<std::size_t>(i)] -= alpha[ij] * tau * e;
      }
    }
  }
  out.loglik = ll;
  return out;
}

std::vector<std::vector<double>> hawkes_residuals(const double* t, const std::int32_t* k, std::size_t n,
                                                  int D, const double* mu, const double* alpha,
                                                  const double* beta) {
  const auto DD = static_cast<std::size_t>(D) * static_cast<std::size_t>(D);
  std::vector<std::vector<double>> res(static_cast<std::size_t>(D));
  std::vector<double> R(DD, 0.0);
  std::vector<double> N(static_cast<std::size_t>(D), 0.0);      // events strictly before current time
  std::vector<double> last(static_cast<std::size_t>(D), -1.0);  // compensator at last event of type i
  double prev_t = n ? t[0] : 0.0;
  const double t0 = prev_t;
  int prev_k = -1;
  for (std::size_t m = 0; m < n; ++m) {
    const double dt = t[m] - prev_t;
    if (prev_k >= 0) N[static_cast<std::size_t>(prev_k)] += 1.0;
    for (int i = 0; i < D; ++i) {
      const double e = std::exp(-beta[i] * dt);
      for (int j = 0; j < D; ++j) {
        const std::size_t ij = static_cast<std::size_t>(i * D + j);
        R[ij] = e * (R[ij] + (prev_k == j ? 1.0 : 0.0));
      }
    }
    const int i = k[m];
    double lam_int = mu[i] * (t[m] - t0);
    for (int j = 0; j < D; ++j) {
      const std::size_t ij = static_cast<std::size_t>(i * D + j);
      lam_int += alpha[ij] * (N[static_cast<std::size_t>(j)] - R[ij]);
    }
    auto& L = last[static_cast<std::size_t>(i)];
    if (L >= 0) res[static_cast<std::size_t>(i)].push_back(lam_int - L);
    L = lam_int;
    prev_t = t[m];
    prev_k = i;
  }
  return res;
}

}  // namespace mirage
