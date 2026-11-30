"""A common market record (1 s grid + taker orders) built from real data or from a simulation
run, and the statistics computed on it. SMM and the fidelity suite both use these, so the
simulated and real numbers always go through the same code."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import polars as pl
from scipy import stats

NS = 10**9


@dataclass
class MarketRecord:
    t0: int
    t1: int
    mid: np.ndarray       # ticks, 1 s as-of grid
    spread: np.ndarray    # ticks, 1 s grid
    depth: np.ndarray     # lots, mean of bid/ask touch size, 1 s grid
    tk_ts: np.ndarray     # taker orders
    tk_sign: np.ndarray
    tk_qty: np.ndarray

    @property
    def seconds(self) -> float:
        return (self.t1 - self.t0) / NS


def _grid(ts: np.ndarray, t0: int, t1: int) -> tuple[np.ndarray, np.ndarray]:
    g = np.arange(t0, t1, NS)
    i = np.searchsorted(ts, g, side="right") - 1
    return g, i


def _from_quotes(ts, bid, ask, bq, aq, t0, t1, tk_ts, tk_sign, tk_qty) -> MarketRecord:
    _, i = _grid(ts, t0, t1)
    ok = i >= 0
    i = np.clip(i, 0, None)
    mid = np.where(ok, (bid[i] + ask[i]) / 2.0, np.nan)
    spread = np.where(ok, (ask[i] - bid[i]).astype(np.float64), np.nan)
    depth = np.where(ok, 0.5 * (bq[i] + aq[i]).astype(np.float64), np.nan)
    m = (tk_ts >= t0) & (tk_ts < t1)
    return MarketRecord(t0, t1, mid, spread, depth, tk_ts[m], tk_sign[m], tk_qty[m])


def record_from_data(bbo: pl.DataFrame, takers: pl.DataFrame, t0: int, t1: int) -> MarketRecord:
    b = bbo.filter((pl.col("ts") >= t0 - 60 * NS) & (pl.col("ts") < t1))
    tk = takers.filter((pl.col("ts") >= t0) & (pl.col("ts") < t1))
    sign = np.where(tk["aggressor"].to_numpy() == 0, 1, -1)
    return _from_quotes(b["ts"].to_numpy(), b["bid"].to_numpy(), b["ask"].to_numpy(), b["bid_qty"].to_numpy(),
                        b["ask_qty"].to_numpy(), t0, t1, tk["ts"].to_numpy(), sign, tk["qty"].to_numpy())


def takers_from_prints(prints: dict[str, np.ndarray], exclude_own: bool = True) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Group simulated prints into taker orders (same timestamp, same aggressor)."""
    ts, ag, q = prints["ts"], prints["aggressor"], prints["qty"]
    if exclude_own and "taker_cls" in prints:
        m = prints["taker_cls"] != 2
        ts, ag, q = ts[m], ag[m], q[m]
    if ts.size == 0:
        return ts, ag.astype(np.int64), q
    brk = np.ones(ts.size, dtype=bool)
    brk[1:] = (ts[1:] != ts[:-1]) | (ag[1:] != ag[:-1])
    gid = np.cumsum(brk) - 1
    qty = np.bincount(gid, weights=q.astype(np.float64)).astype(np.int64)
    first = np.nonzero(brk)[0]
    return ts[first], np.where(ag[first] == 0, 1, -1), qty


def record_from_sim(mids: dict[str, np.ndarray], prints: dict[str, np.ndarray], t0: int, t1: int) -> MarketRecord:
    tts, ts_sign, tq = takers_from_prints(prints)
    return _from_quotes(mids["ts"], mids["bid"], mids["ask"], mids["bid_qty"], mids["ask_qty"], t0, t1,
                        tts, ts_sign, tq)


# ------------------------------------------------------------------ statistics
def returns(rec: MarketRecord, step_s: int) -> np.ndarray:
    m = rec.mid[::step_s]
    m = m[np.isfinite(m) & (m > 0)]
    return np.diff(np.log(m)) if m.size > 1 else np.zeros(0)


def pooled_returns(recs: list[MarketRecord], step_s: int) -> np.ndarray:
    return np.concatenate([returns(r, step_s) for r in recs]) if recs else np.zeros(0)


def excess_kurtosis(r: np.ndarray) -> float:
    return float(stats.kurtosis(r, fisher=True)) if r.size > 10 else float("nan")


def hill_alpha(r: np.ndarray, top: float = 0.05) -> float:
    x = np.sort(np.abs(r[r != 0]))[::-1]
    k = max(5, int(top * x.size))
    if x.size <= k + 1:
        return float("nan")
    return float(1.0 / np.mean(np.log(x[:k] / x[k])))


def acf(x: np.ndarray, lags: int) -> np.ndarray:
    x = np.asarray(x, dtype=np.float64)
    x = x - x.mean()
    n = x.size
    if n <= lags + 1:
        return np.full(lags, np.nan)
    f = np.fft.rfft(x, 2 * n)
    a = np.fft.irfft(f * np.conj(f))[: lags + 1]
    a = a / (n - np.arange(lags + 1))
    return a[1:] / a[0] if a[0] > 0 else np.full(lags, np.nan)


def pooled_acf(series: list[np.ndarray], lags: int) -> np.ndarray:
    """Average of per-window ACFs, weighted by usable length (windows are not concatenated)."""
    out, w = np.zeros(lags), np.zeros(lags)
    for s in series:
        if s.size <= 2:
            continue
        a = acf(s, min(lags, s.size - 2))
        L = a.size
        good = np.isfinite(a)
        out[:L][good] += a[good] * (s.size - np.arange(1, L + 1))[good]
        w[:L][good] += (s.size - np.arange(1, L + 1))[good]
    with np.errstate(invalid="ignore"):
        return np.where(w > 0, out / np.maximum(w, 1e-12), np.nan)


def sign_acf_exponent(signs: list[np.ndarray], lo: int = 2, hi: int = 200) -> tuple[float, np.ndarray]:
    a = pooled_acf([s.astype(np.float64) for s in signs], hi)
    lag = np.arange(1, hi + 1)
    m = (lag >= lo) & np.isfinite(a) & (a > 0)
    if m.sum() < 5:
        return float("nan"), a
    slope, _ = np.polyfit(np.log(lag[m]), np.log(a[m]), 1)
    return float(-slope), a


def smm_moments(recs: list[MarketRecord]) -> dict[str, float]:
    sp = np.concatenate([r.spread for r in recs])
    dp = np.concatenate([r.depth for r in recs])
    r1 = pooled_returns(recs, 1)
    r10 = pooled_returns(recs, 10)
    r60 = pooled_returns(recs, 60)
    secs = sum(r.seconds for r in recs)
    n_tk = sum(r.tk_ts.size for r in recs)
    q = np.concatenate([r.tk_qty for r in recs]) if n_tk else np.zeros(1)
    abs1 = pooled_acf([np.abs(returns(r, 10)) for r in recs], 5)
    return {
        "spread_mean": float(np.nanmean(sp)),
        "log_depth_mean": float(np.nanmean(np.log1p(dp))),
        "vol_1s_bps": float(np.std(r1) * 1e4),
        "vol_60s_bps": float(np.std(r60) * 1e4) if r60.size > 2 else float("nan"),
        "kurt_10s": excess_kurtosis(r10),
        "taker_rate": n_tk / secs,
        "log_taker_size": float(np.mean(np.log(np.maximum(q, 1)))),
        "absacf_10s_lag1": float(abs1[0]) if abs1.size else float("nan"),
    }
