"""Market-level parameters: ADV, intraday volume curve, volatility, spread, depth,
temporary-impact slope (for Almgren-Chriss) and touch resilience."""

from __future__ import annotations

from typing import Any

import numpy as np
import polars as pl

from mirage.calibrate.common import NS, asof_before, mid_on_grid
from mirage.data.l2approx import day_start_ns


def daily_volume(trades: pl.DataFrame) -> int:
    return int(trades["qty"].sum())


def minute_volume(trades: pl.DataFrame, date: str) -> np.ndarray:
    d0 = day_start_ns(date)
    m = np.clip((trades["ts"].to_numpy() - d0) // (60 * NS), 0, 1439).astype(int)
    return np.bincount(m, weights=trades["qty"].to_numpy().astype(np.float64), minlength=1440)


def volume_curve(minute_vols: list[np.ndarray], smooth_min: int = 15) -> dict[str, Any]:
    v = np.mean(minute_vols, axis=0)
    k = np.ones(smooth_min) / smooth_min
    ext = np.concatenate([v[-smooth_min:], v, v[:smooth_min]])
    sm = np.convolve(ext, k, mode="same")[smooth_min:-smooth_min]
    share = sm / sm.sum()
    hourly = share.reshape(24, 60).sum(axis=1)
    return {"minute_share": share.tolist(), "hourly_share": hourly.tolist(), "smooth_minutes": smooth_min}


def vol_stats(bbo: pl.DataFrame, date: str, tick: float) -> dict[str, float]:
    d0 = day_start_ns(date)
    m = mid_on_grid(bbo, d0, d0 + 86400 * NS, 60 * NS)
    m = m[np.isfinite(m)]
    r = np.diff(np.log(m))
    dusd = np.diff(m) * tick
    return {"sigma_1m_log": float(r.std()), "sigma_usd_per_sqrt_s": float(dusd.std() / np.sqrt(60.0)),
            "mid_mean_usd": float(m.mean() * tick)}


def spread_depth(bbo: pl.DataFrame, sample_ns: int = NS) -> dict[str, float]:
    """Time-sampled (1 s) spread and touch-depth statistics."""
    ts = bbo["ts"].to_numpy()
    grid = np.arange(ts[0], ts[-1], sample_ns)
    i = np.searchsorted(ts, grid, side="right") - 1
    sp = (bbo["ask"].to_numpy() - bbo["bid"].to_numpy())[i]
    dq = 0.5 * (bbo["bid_qty"].to_numpy() + bbo["ask_qty"].to_numpy())[i]
    return {"spread_mean_ticks": float(sp.mean()), "spread_p_one_tick": float(np.mean(sp == 1)),
            "touch_depth_mean_lots": float(dq.mean()), "touch_depth_median_lots": float(np.median(dq))}


def temp_impact(bbo: pl.DataFrame, takers: pl.DataFrame, tick: float, lot: float) -> dict[str, float]:
    """Slope b of per-BTC slippage vs order size: (vwap - touch)*sign [USD] = b * q [BTC]."""
    ts = takers["ts"].to_numpy()
    i = asof_before(bbo, ts)
    ok = i >= 0
    i = np.clip(i, 0, None)
    buy = takers["aggressor"].to_numpy() == 0
    touch = np.where(buy, bbo["ask"].to_numpy()[i], bbo["bid"].to_numpy()[i]).astype(np.float64)
    sgn = np.where(buy, 1.0, -1.0)
    slip = sgn * (takers["vwap_px"].to_numpy() - touch) * tick
    q = takers["qty"].to_numpy() * lot
    m = ok & np.isfinite(slip) & (q > 0)
    slip, q = slip[m], q[m]
    b = float(np.sum(slip * q) / np.sum(q * q))
    big = q >= np.quantile(q, 0.99)
    b_big = float(np.sum(slip[big] * q[big]) / np.sum(q[big] ** 2))
    return {"temp_impact_usd_per_btc_per_btc": b, "temp_impact_large_orders": b_big,
            "mean_slippage_usd": float(slip.mean())}


def resilience(bbo: pl.DataFrame, takers: pl.DataFrame, cap_s: float = 30.0, max_events: int = 20000) -> dict[str, float]:
    """Touch refill after takers that consume >= half the touch without moving it: time until
    the touch queue is back to its pre-trade size. The exponential decay time is median/ln 2."""
    bts = bbo["ts"].to_numpy()
    bq = bbo["bid_qty"].to_numpy()
    aq = bbo["ask_qty"].to_numpy()
    bid = bbo["bid"].to_numpy()
    ask = bbo["ask"].to_numpy()
    tk = takers.filter(pl.col("levels") == 1)
    ts = tk["ts"].to_numpy()
    buy = tk["aggressor"].to_numpy() == 0
    q = tk["qty"].to_numpy()
    i = asof_before(bbo, ts)
    times: list[float] = []
    cap = int(cap_s * NS)
    for n in range(ts.size):
        if len(times) >= max_events:
            break
        j = i[n]
        if j < 0:
            continue
        pre = aq[j] if buy[n] else bq[j]
        px = ask[j] if buy[n] else bid[j]
        if q[n] < 0.5 * pre:
            continue
        k = np.searchsorted(bts, ts[n], side="right")
        end = np.searchsorted(bts, ts[n] + cap, side="right")
        if k >= end:
            continue
        sl = slice(k, end)
        same = (ask[sl] == px) if buy[n] else (bid[sl] == px)
        qq = aq[sl] if buy[n] else bq[sl]
        hit = np.nonzero(~same | (qq >= pre))[0]
        if hit.size == 0:
            times.append(cap_s)
            continue
        h = hit[0]
        if not same[h]:
            continue  # price moved: not a refill observation
        times.append((bts[k + h] - ts[n]) / NS)
    t = np.asarray(times)
    med = float(np.median(t)) if t.size else float("nan")
    return {"refill_median_s": med, "refill_n": int(t.size), "resilience_s": med / np.log(2.0) if t.size else float("nan"),
            "refill_censored_share": float(np.mean(t >= cap_s)) if t.size else float("nan")}
