"""Multivariate exponential Hawkes MLE (SciPy L-BFGS-B, analytical gradient from C++)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
from scipy import optimize, stats

from mirage import _core as C

NAMES = ["buy_market", "sell_market", "limit", "cancel"]


@dataclass
class HawkesFit:
    mu: np.ndarray
    alpha: np.ndarray
    beta: np.ndarray
    loglik: float
    n_events: int
    converged: bool
    message: str

    @property
    def branching_ratio(self) -> float:
        return float(np.max(np.abs(np.linalg.eigvals(self.alpha))))

    def stationary_rates(self) -> np.ndarray:
        D = self.mu.size
        return np.linalg.solve(np.eye(D) - self.alpha, self.mu)


def loglik_np(t: np.ndarray, k: np.ndarray, D: int, T: float, mu, alpha, beta) -> float:
    """Pure-NumPy reference implementation (O(N^2)); used in tests on small samples."""
    ll = 0.0
    for n in range(t.size):
        i = k[n]
        dt = t[n] - t[:n]
        lam = mu[i] + np.sum(alpha[i, k[:n]] * beta[i] * np.exp(-beta[i] * dt))
        ll += np.log(lam)
    t0 = t[0] if t.size else 0.0
    ll -= np.sum(mu) * (T - t0)
    for n in range(t.size):
        j = k[n]
        ll -= np.sum(alpha[:, j] * (1.0 - np.exp(-beta * (T - t[n]))))
    return float(ll)


def _unpack(theta: np.ndarray, D: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    e = np.exp(theta)
    return e[:D], e[D:D + D * D].reshape(D, D), e[D + D * D:]


def fit(streams: list[tuple[np.ndarray, np.ndarray, float]], D: int = 4, starts: int = 3,
        seed: int = 0) -> HawkesFit:
    """Joint MLE over independent windows (log-likelihoods add)."""
    rng = np.random.default_rng(seed)
    n_tot = sum(s[0].size for s in streams)
    T_tot = sum(s[2] for s in streams)
    counts = np.zeros(D)
    for _t, k, _T in streams:
        counts += np.bincount(k, minlength=D)
    base_rate = np.maximum(counts / max(T_tot, 1e-9), 1e-6)

    def nll(theta: np.ndarray) -> tuple[float, np.ndarray]:
        mu, al, be = _unpack(theta, D)
        ll, g = 0.0, np.zeros_like(theta)
        for t, k, T in streams:
            v, gm, ga, gb = C.hawkes_loglik(t, k, D, T, mu, al.ravel(), be, True)
            ll += v
            g[:D] += gm
            g[D:D + D * D] += ga
            g[D + D * D:] += gb
        g *= np.exp(theta)  # chain rule for log-parameters
        return -ll / n_tot, -g / n_tot

    best: optimize.OptimizeResult | None = None
    beta_starts = [1.0, 10.0, 100.0, 3.0, 30.0]
    for s in range(starts):
        mu0 = base_rate * 0.5
        al0 = np.full((D, D), 0.4 / D) * (1.0 + 0.2 * rng.uniform(-1, 1, size=(D, D)))
        be0 = np.full(D, beta_starts[s % len(beta_starts)])
        theta0 = np.log(np.concatenate([mu0, al0.ravel(), be0]))
        bounds = [(-20, 10)] * D + [(-20, np.log(0.99))] * (D * D) + [(np.log(1e-3), np.log(1e4))] * D
        r = optimize.minimize(nll, theta0, jac=True, method="L-BFGS-B", bounds=bounds,
                              options={"maxiter": 500, "ftol": 1e-10})
        if best is None or r.fun < best.fun:
            best = r
    assert best is not None
    mu, al, be = _unpack(best.x, D)
    return HawkesFit(mu=mu, alpha=al, beta=be, loglik=float(-best.fun * n_tot), n_events=n_tot,
                     converged=bool(best.success), message=str(best.message))


def poisson_loglik(streams: list[tuple[np.ndarray, np.ndarray, float]], D: int) -> float:
    ll = 0.0
    n = np.zeros(D)
    T = 0.0
    for _t, k, Tw in streams:
        n += np.bincount(k, minlength=D)
        T += Tw
    rate = np.maximum(n / T, 1e-12)
    ll = float(np.sum(n * np.log(rate)) - np.sum(rate * T))
    return ll


def goodness_of_fit(f: HawkesFit, streams: list[tuple[np.ndarray, np.ndarray, float]]) -> dict[str, Any]:
    D = f.mu.size
    res: list[list[float]] = [[] for _ in range(D)]
    pres: list[list[float]] = [[] for _ in range(D)]
    rates = np.zeros(D)
    T = 0.0
    for _t, k, Tw in streams:
        rates += np.bincount(k, minlength=D)
        T += Tw
    rates /= T
    for t, k, _T in streams:
        r = C.hawkes_residuals(t, k, D, f.mu, f.alpha.ravel(), f.beta)
        for i in range(D):
            res[i] += list(np.asarray(r[i]))
            ti = t[k == i]
            pres[i] += list(np.diff(ti) * rates[i])
    p = np.linspace(0.01, 0.99, 99)
    theo = -np.log1p(-p)
    out: dict[str, Any] = {"quantiles_p": p.tolist(), "exp_quantiles": theo.tolist(), "dims": {}}
    for i in range(D):
        x = np.asarray(res[i])
        y = np.asarray(pres[i])
        if x.size < 10:
            continue
        out["dims"][NAMES[i]] = {
            "n": int(x.size),
            "ks_hawkes": float(stats.kstest(x, "expon").statistic),
            "ks_poisson": float(stats.kstest(y, "expon").statistic),
            "qq_hawkes": np.quantile(x, p).tolist(),
            "qq_poisson": np.quantile(y, p).tolist(),
            "mean_residual": float(x.mean()),
        }
    return out


def to_dict(f: HawkesFit) -> dict[str, Any]:
    return {
        "names": NAMES[: f.mu.size], "mu": f.mu.tolist(), "alpha": f.alpha.tolist(), "beta": f.beta.tolist(),
        "branching_ratio": f.branching_ratio, "stationary_rates": f.stationary_rates().tolist(),
        "loglik": f.loglik, "n_events": f.n_events, "converged": f.converged, "message": f.message,
    }
