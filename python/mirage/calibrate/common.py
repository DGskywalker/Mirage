"""Shared helpers for calibration: train/test split, as-of quotes, window selection."""

from __future__ import annotations

from typing import Any

import numpy as np
import polars as pl

from mirage.config import profile_days
from mirage.data.l2approx import day_start_ns

NS = 10**9


def train_days(prof: dict[str, Any]) -> list[str]:
    days = profile_days(prof)
    return days[: int(prof["data"]["train_days"])]


def test_days(prof: dict[str, Any]) -> list[str]:
    days = profile_days(prof)
    return days[int(prof["data"]["train_days"]):]


def asof_before(bbo: pl.DataFrame, ts: np.ndarray) -> np.ndarray:
    """Index of the last quote strictly before each ``ts`` (-1 if none)."""
    q = bbo["ts"].to_numpy()
    return np.searchsorted(q, ts, side="left") - 1


def mid2_series(bbo: pl.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """(ts, mid2) of the quote stream (mid in half ticks, integer)."""
    return bbo["ts"].to_numpy(), (bbo["bid"].to_numpy() + bbo["ask"].to_numpy())


def mid_on_grid(bbo: pl.DataFrame, t0: int, t1: int, step_ns: int) -> np.ndarray:
    """As-of mid (ticks, float) sampled every ``step_ns`` in [t0, t1)."""
    ts, m2 = mid2_series(bbo)
    grid = np.arange(t0, t1, step_ns)
    i = np.searchsorted(ts, grid, side="right") - 1
    out = np.where(i >= 0, m2[np.clip(i, 0, None)] / 2.0, np.nan)
    return out


def busy_windows(prof: dict[str, Any], days: list[str], n: int, minutes: float, seed: int,
                 trades_by_day: dict[str, pl.DataFrame], busy_q: float = 0.5) -> list[tuple[str, int, int]]:
    """Deterministically pick ``n`` windows among hours whose taker volume is at or above the
    ``busy_q`` quantile of all hours (``busy_q = 0`` samples hours uniformly)."""
    rng = np.random.default_rng(seed)
    cands: list[tuple[str, int, float]] = []
    for d in days:
        tr = trades_by_day[d]
        d0 = day_start_ns(d)
        hr = ((tr["ts"].to_numpy() - d0) // (3600 * NS)).astype(int)
        vol = np.bincount(np.clip(hr, 0, 23), weights=tr["qty"].to_numpy(), minlength=24)
        for h in range(24):
            cands.append((d, h, float(vol[h])))
    vols = np.array([c[2] for c in cands])
    thr = np.quantile(vols, busy_q)
    busy = [c for c in cands if c[2] >= thr]
    pick = rng.choice(len(busy), size=min(n, len(busy)), replace=False)
    out = []
    for j in sorted(pick.tolist()):
        d, h, _ = busy[j]
        off = int(rng.uniform(0, max(0.0, 60 - minutes)) * 60 * NS)
        t0 = day_start_ns(d) + h * 3600 * NS + off
        out.append((d, t0, t0 + int(minutes * 60 * NS)))
    return out
