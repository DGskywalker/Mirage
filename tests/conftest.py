"""Test fixtures. All market data here is SYNTHETIC: a generated random-walk market written
in the Binance archive CSV formats, then normalised by the real pipeline code."""

from __future__ import annotations

import datetime as dt
import os
from pathlib import Path

import numpy as np
import pytest

DAYS = ["2024-01-01", "2024-01-02", "2024-01-03"]


def _day0(d: str) -> int:
    return int(dt.datetime.fromisoformat(d).replace(tzinfo=dt.UTC).timestamp() * 1000)


def write_synthetic_day(raw: Path, date: str, seed: int, quote_every_ms: int = 1000) -> dict[str, str]:
    """SYNTHETIC: one day of bookTicker, aggTrades and bookDepth CSVs (archive formats)."""
    rng = np.random.default_rng(seed)
    t0 = _day0(date)
    n = 86_400_000 // quote_every_ms
    ts = t0 + np.arange(n, dtype=np.int64) * quote_every_ms + rng.integers(0, quote_every_ms // 2, n)
    steps = rng.choice([-1, 0, 0, 0, 1], size=n) * (1 + (rng.random(n) < 0.05) * rng.integers(1, 6, n))
    bid = 700_000 + np.cumsum(steps)
    spread = 1 + (rng.random(n) < 0.08).astype(int)
    ask = bid + spread
    bq = rng.lognormal(1.0, 0.8, n).round(3) + 0.001
    aq = rng.lognormal(1.0, 0.8, n).round(3) + 0.001
    # a few bad rows for the integrity checks
    bad = rng.choice(n, 5, replace=False)
    ask[bad[:2]] = bid[bad[:2]] - 1  # crossed
    bq[bad[2]] = 0.0
    bt = raw / f"BTCUSDT-bookTicker-{date}.csv"
    with open(bt, "w") as f:
        f.write("update_id,best_bid_price,best_bid_qty,best_ask_price,best_ask_qty,transaction_time,event_time\n")
        for i in range(n):
            f.write(f"{i + 1},{bid[i] / 10:.1f},{bq[i]:.3f},{ask[i] / 10:.1f},{aq[i]:.3f},{ts[i]},{ts[i] + 1}\n")
    # trades: Poisson ~0.6/s, at or through the touch
    m = rng.poisson(0.6 * 86400)
    tt = np.sort(t0 + rng.integers(0, 86_400_000, m))
    idx = np.clip(np.searchsorted(ts, tt, side="right") - 1, 0, n - 1)
    buy = rng.random(m) < 0.5
    through = rng.integers(0, 2, m) * (rng.random(m) < 0.1)
    px = np.where(buy, ask[idx] + through, bid[idx] - through)
    q = rng.lognormal(-2.5, 1.5, m).round(3) + 0.001
    agg = raw / f"BTCUSDT-aggTrades-{date}.csv"
    with open(agg, "w") as f:
        f.write("agg_trade_id,price,quantity,first_trade_id,last_trade_id,transact_time,is_buyer_maker\n")
        for i in range(m):
            f.write(f"{1000 + i},{px[i] / 10:.1f},{q[i]:.3f},{i},{i},{tt[i]},{'false' if buy[i] else 'true'}\n")
    # bookDepth bands every 30 s
    dep = raw / f"BTCUSDT-bookDepth-{date}.csv"
    with open(dep, "w") as f:
        f.write("timestamp,percentage,depth,notional\n")
        for s in range(0, 86400, 30):
            stamp = (dt.datetime.fromisoformat(date) + dt.timedelta(seconds=s)).strftime("%Y-%m-%d %H:%M:%S")
            for pct in (-2, -1, 1, 2):
                d = (300 if abs(pct) == 1 else 700) * float(rng.uniform(0.8, 1.2))
                f.write(f"{stamp},{pct},{d:.3f},{d * 70000:.1f}\n")
    return {"bookTicker": str(bt), "aggTrades": str(agg), "bookDepth": str(dep)}


def test_profile() -> dict:
    from mirage.config import deep_merge, load_profile

    p = load_profile("small")
    p = deep_merge(p, {
        "data": {"start": DAYS[0], "end": DAYS[-1], "train_days": 2},
        "calibration": {"hawkes": {"windows": 2, "window_minutes": 4, "starts": 1},
                        "smm": {"trials": 3, "windows": 2, "window_minutes": 4, "seeds_per_trial": 1}},
        "fidelity": {"segment_hours": 24, "synthetic_segments": 1,
                     "metaorder": {"sizes_pct_adv": [0.5, 1, 2, 4], "horizon_minutes": 3, "start_hours_utc": [3],
                                   "seeds": 1}},
        "tournament": {"horizon_minutes": 3, "sizes_pct_adv": [1.0], "start_hours_utc": [6], "rhos": [0.0, 1.0],
                       "seeds": 2, "bootstrap": 100, "markout_s": [1, 10]},
        "rl": {"total_steps": 64, "rollout": 64, "seeds": [5], "eval_seeds": 1, "episode_minutes": 2,
               "size_pct_adv": 1.0, "val_hours_utc": [5]},
    })
    p["profile"] = "test"
    return p


@pytest.fixture(scope="session")
def env_dirs(tmp_path_factory: pytest.TempPathFactory):
    root = tmp_path_factory.mktemp("mirage")
    os.environ["MIRAGE_DATA_DIR"] = str(root / "data")
    os.environ["MIRAGE_ARTIFACTS_DIR"] = str(root / "artifacts")
    os.environ["MIRAGE_WORKERS"] = "2"
    return root


@pytest.fixture(scope="session")
def market(env_dirs: Path):
    """SYNTHETIC normalised market for DAYS, built through mirage.data.normalise."""
    from mirage.data.normalise import normalise_day

    prof = test_profile()
    raw = env_dirs / "raw"
    raw.mkdir()
    quality = {}
    for i, d in enumerate(DAYS):
        csvs = write_synthetic_day(raw, d, seed=100 + i)
        quality[d] = normalise_day(prof, d, csvs)
    return {"prof": prof, "quality": quality, "root": env_dirs}


@pytest.fixture(scope="session")
def calibrated(market):
    from mirage.calibrate.run import calibrate

    return {**market, "cal": calibrate(market["prof"])}
