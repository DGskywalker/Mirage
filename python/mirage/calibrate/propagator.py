"""Transient-impact (propagator) calibration in trade time. See docs/design/05."""

from __future__ import annotations

from typing import Any

import numpy as np
import polars as pl
from scipy import optimize

from mirage.calibrate.common import asof_before


def trade_series(bbo: pl.DataFrame, takers: pl.DataFrame) -> dict[str, np.ndarray]:
    """Per taker order: sign (+1 buy), size (lots), mid (ticks) strictly before it."""
    ts = takers["ts"].to_numpy()
    i = asof_before(bbo, ts)
    ok = i >= 0
    bid, ask = bbo["bid"].to_numpy(), bbo["ask"].to_numpy()
    mid = np.where(ok, (bid[np.clip(i, 0, None)] + ask[np.clip(i, 0, None)]) / 2.0, np.nan)
    eps = np.where(takers["aggressor"].to_numpy() == 0, 1.0, -1.0)
    return {"ts": ts[ok], "eps": eps[ok], "v": takers["qty"].to_numpy()[ok].astype(np.float64), "mid": mid[ok]}


def sign_acf(eps: np.ndarray, L: int) -> np.ndarray:
    """C(0..L) of the sign series via FFT."""
    x = eps - 0.0  # signs are used raw: C(l) = E[eps_n eps_{n+l}]
    n = x.size
    f = np.fft.rfft(x, 2 * n)
    ac = np.fft.irfft(f * np.conj(f))[: L + 1] / (n - np.arange(L + 1))
    return ac


def response(eps: np.ndarray, mid: np.ndarray, L: int) -> np.ndarray:
    """R(1..L) = E[eps_n (m_{n+l} - m_n)] in ticks."""
    out = np.zeros(L)
    for l in range(1, L + 1):
        out[l - 1] = float(np.mean(eps[:-l] * (mid[l:] - mid[:-l])))
    return out


def solve_kernel(R: np.ndarray, C: np.ndarray) -> np.ndarray:
    """Solve the discrete TIM identity for G(1..L) by NNLS (G(j > L) held at G(L))."""
    L = R.size

    def g_index(j: int) -> int:
        return min(j, L) - 1

    A = np.zeros((L, L))
    for l in range(1, L + 1):
        for n in range(0, l):
            A[l - 1, g_index(l - n)] += C[n]
        for n in range(1, L + 1):
            if n >= C.size:
                break
            A[l - 1, g_index(l + n)] += C[n]
            A[l - 1, g_index(n)] -= C[n]
    G, _ = optimize.nnls(A, R, maxiter=50 * L)
    return G


def fit_power(G: np.ndarray) -> dict[str, float]:
    """Fit G(l) = g0 (1 + l/l0)^-beta on the decaying part (lags at and after the peak).

    The empirical kernel first rises over a few trades (the quote needs a few trades to
    re-centre) and then decays; the model kernel is monotone, so the rising part is
    excluded and reported as ``peak_lag``."""
    peak = int(np.argmax(G))
    lag = np.arange(1, G.size + 1, dtype=np.float64)[peak:]
    g = G[peak:]

    def f(p: np.ndarray) -> np.ndarray:
        g0, l0, b = p
        return g0 * (1.0 + lag / l0) ** (-b) - g

    r = optimize.least_squares(f, x0=[max(float(g[0]), 1e-3), 10.0, 0.4], bounds=([0, 0.05, 0.0], [np.inf, 1e5, 3.0]))
    g0, l0, b = r.x
    return {"g0_ticks": float(g0), "tau0_trades": float(l0), "beta": float(b), "peak_lag": peak + 1,
            "rmse": float(np.sqrt(np.mean(r.fun**2)))}


def fit_gamma(C: np.ndarray, lo: int = 5, hi: int | None = None) -> float:
    hi = hi or C.size - 1
    lag = np.arange(lo, hi + 1)
    c = C[lo: hi + 1]
    m = c > 0
    if m.sum() < 5:
        return float("nan")
    slope, _ = np.polyfit(np.log(lag[m]), np.log(c[m]), 1)
    return float(-slope)


def fit_delta(eps: np.ndarray, v: np.ndarray, mid: np.ndarray, bins: int = 12) -> dict[str, Any]:
    """Slope of log E[eps * dm | v] against log v (single-trade impact, next-trade horizon)."""
    dm = eps[:-1] * (mid[1:] - mid[:-1])
    vv = v[:-1]
    edges = np.unique(np.quantile(vv, np.linspace(0, 1, bins + 1)))
    idx = np.clip(np.searchsorted(edges, vv, side="right") - 1, 0, edges.size - 2)
    xs, ys, ns = [], [], []
    for b in range(edges.size - 1):
        m = idx == b
        if m.sum() < 200:
            continue
        r = float(dm[m].mean())
        if r <= 0:
            continue
        xs.append(float(np.exp(np.log(vv[m]).mean())))
        ys.append(r)
        ns.append(int(m.sum()))
    if len(xs) < 3:
        return {"delta": float("nan"), "bins": []}
    slope, _ = np.polyfit(np.log(xs), np.log(ys), 1)
    return {"delta": float(slope), "bins": [{"v": x, "impact": y, "n": n} for x, y, n in zip(xs, ys, ns, strict=False)]}


def calibrate(series: list[dict[str, np.ndarray]], L: int = 800, seconds: float = 0.0) -> dict[str, Any]:
    """``series``: per-day trade series. Statistics are averaged with trade-count weights."""
    Cs, Rs, ws = [], [], []
    for s in series:
        if s["eps"].size < 10 * L:
            continue
        Cs.append(sign_acf(s["eps"], L))
        Rs.append(response(s["eps"], s["mid"], L))
        ws.append(s["eps"].size)
    w = np.asarray(ws, dtype=np.float64) / np.sum(ws)
    C = np.sum([wi * c for wi, c in zip(w, Cs, strict=False)], axis=0)
    R = np.sum([wi * r for wi, r in zip(w, Rs, strict=False)], axis=0)
    G = solve_kernel(R, C)
    pw = fit_power(G)
    gamma = fit_gamma(C)
    eps = np.concatenate([s["eps"] for s in series])
    v = np.concatenate([s["v"] for s in series])
    mid = np.concatenate([s["mid"] for s in series])
    dl = fit_delta(eps, v, mid)
    n_trades = int(sum(ws))
    rate = n_trades / seconds if seconds > 0 else float("nan")
    return {
        "lags": L, "C": C.tolist(), "R": R.tolist(), "G": G.tolist(), "fit": pw,
        "gamma_sign_acf": gamma, "beta_theory": (1.0 - gamma) / 2.0 if np.isfinite(gamma) else float("nan"),
        "delta": dl["delta"], "delta_bins": dl["bins"], "n_trades": n_trades, "trade_rate_per_s": rate,
        "tau0_s": pw["tau0_trades"] / rate if rate == rate and rate > 0 else float("nan"),
        "vbar_lots": float(v.mean()),
    }
