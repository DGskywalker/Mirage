"""The tournament: every algo on the same market scenarios (held-out days), at each rho,
across seeds. Runs are content-addressed and cached; each writes a manifest with its
event-log hashes. Results: ``artifacts/tournament/runs.parquet`` and ``summary.json``."""

from __future__ import annotations

import multiprocessing as mp
import time
from functools import lru_cache
from typing import Any

import numpy as np
import polars as pl

from mirage.calibrate.common import NS, test_days
from mirage.data.l2approx import day_start_ns
from mirage.data.load import data_hash, day_table
from mirage.engine import BUY, SELL, ExecSpec, run_execution
from mirage.fidelity.suite import require_certified
from mirage.manifest import build_manifest, run_key, write_manifest
from mirage.tournament.stats import summarise
from mirage.tournament.tca import tca
from mirage.util import artifacts_dir, git_sha, machine_info, read_json, workers, write_json


def algo_params(prof: dict[str, Any], algo: str) -> dict[str, Any]:
    t = prof["tournament"]
    if algo == "pov":
        return {"rate": float(t["pov_rate"])}
    if algo == "almgren_chriss":
        return {"risk_aversion": float(t["ac_risk_aversion"])}
    return {}


def tasks(prof: dict[str, Any], algos: list[str] | None = None) -> list[dict[str, Any]]:
    t = prof["tournament"]
    cal = read_json(artifacts_dir() / "calibration" / "calibration.json")
    adv = float(cal["adv"]["lots"])
    out = []
    for d in test_days(prof):
        for size in t["sizes_pct_adv"]:
            qty = max(1, int(round(adv * float(size) / 100.0)))
            for side in t["sides"]:
                for h in t["start_hours_utc"]:
                    for rho in t["rhos"]:
                        for seed in range(int(t["seeds"])):
                            for a in algos or t["algos"]:
                                out.append({"date": d, "size_pct_adv": float(size), "qty": qty,
                                            "side": BUY if side == "buy" else SELL, "start_hour": int(h),
                                            "rho": float(rho), "seed": seed, "algo": a})
    return out


@lru_cache(maxsize=4)
def _hist_mid(symbol: str, date: str) -> tuple[np.ndarray, np.ndarray]:
    b = day_table(symbol, date, "bbo")
    return b["ts"].to_numpy(), (b["bid"].to_numpy() + b["ask"].to_numpy())


_PROF: dict[str, Any] = {}
_DHASH: dict[str, str] = {}


def _init(prof: dict[str, Any], dhash: dict[str, str]) -> None:
    _PROF.clear()
    _PROF.update(prof)
    _DHASH.clear()
    _DHASH.update(dhash)


def run_task(task: dict[str, Any]) -> dict[str, Any]:
    from mirage.algos import make_algo

    prof = _PROF
    t = prof["tournament"]
    spec = ExecSpec(date=task["date"], t_start=day_start_ns(task["date"]) + task["start_hour"] * 3600 * NS,
                    horizon_s=float(t["horizon_minutes"]) * 60, side=task["side"], qty=task["qty"], rho=task["rho"],
                    seed=10_000 + task["seed"], decision_s=float(t["decision_s"]),
                    markout_s=tuple(float(x) for x in t["markout_s"]))
    params = algo_params(prof, task["algo"])
    man = build_manifest(prof, spec, task["algo"], params, _DHASH[task["date"]])
    key = run_key(man)
    cache = artifacts_dir() / "cache" / f"{key}.json"
    if cache.exists():
        row = read_json(cache)
        row["cached"] = True
        return row
    res = run_execution(prof, spec, make_algo(task["algo"], params))
    tc = tca(res, _hist_mid(prof["instrument"]["symbol"], task["date"]))
    write_manifest(man, {"full_hash": res.full_hash, "market_hash": res.market_hash})
    comp = tc["components_bps"]
    row = {**task, "run_id": key, "cost_bps": tc["cost_bps"], "completion_bps": tc["completion_bps"],
           "is_bps": tc["is_bps"], "spread_bps": comp["spread"], "impact_bps": comp["impact"],
           "timing_bps": comp["timing"], "opportunity_bps": comp["opportunity"], "fees_bps": comp["fees"],
           "fill_rate": tc["fill_rate"], "passive_fill_ratio": tc["passive_fill_ratio"],
           "participation": tc["participation"], "vwap_slippage_bps": tc["vwap_slippage_bps"],
           "orders_sent": tc["orders_sent"], "rejects": sum(tc["rejects"].values()),
           "full_hash": res.full_hash, "market_hash": res.market_hash, "wall_s": res.wall_s,
           "events": int(res.stats["events_processed"])}
    for h, v in (tc.get("markouts_bps") or {}).items():
        row[f"markout_{h}"] = v
    write_json(cache, row)
    row["cached"] = False
    return row


def run_tournament(prof: dict[str, Any], *, force: bool = False, n_workers: int | None = None, log=print) -> dict[str, Any]:
    t0 = time.perf_counter()
    gate = require_certified(force)
    tl = tasks(prof)
    sym = prof["instrument"]["symbol"]
    dh = {d: data_hash(sym, [d]) for d in test_days(prof)}
    n_workers = n_workers or workers()
    log(f"[tournament] {len(tl)} runs on {n_workers} workers; fidelity {gate['stamp']}")
    rows = []
    ctx = mp.get_context("spawn")
    with ctx.Pool(n_workers, initializer=_init, initargs=(prof, dh)) as pool:
        for i, r in enumerate(pool.imap_unordered(run_task, tl, chunksize=4)):
            rows.append(r)
            if (i + 1) % max(1, len(tl) // 10) == 0:
                log(f"[tournament]   {i + 1}/{len(tl)} ({time.perf_counter() - t0:.0f}s)")
    df = pl.DataFrame(rows).sort(["algo", "rho", "date", "size_pct_adv", "side", "start_hour", "seed"])
    out_dir = artifacts_dir() / "tournament"
    out_dir.mkdir(parents=True, exist_ok=True)
    df.write_parquet(out_dir / "runs.parquet")
    summ = summarise(df, int(prof["tournament"]["bootstrap"]), seed=0)
    wall = time.perf_counter() - t0
    sim_events = int(df["events"].sum())
    sim_wall = float(df["wall_s"].sum())
    summary = {
        "profile": prof["profile"], "stamp": gate["stamp"], "certified": gate["certified"], "git_sha": git_sha(),
        "held_out_days": test_days(prof), "grid": prof["tournament"], "n_runs": df.height,
        "n_cached": int(df["cached"].sum()), "wall_s": wall, "sim_events": sim_events, "sim_wall_s": sim_wall,
        "events_per_s_per_core": sim_events / sim_wall if sim_wall > 0 else None, "workers": n_workers,
        "machine": machine_info(), **summ,
    }
    write_json(out_dir / "summary.json", summary)
    log(f"[tournament] done in {wall:.0f}s ({summary['n_cached']} cached); stamp {gate['stamp']}")
    for g in summ["mirage_gap"]:
        log(f"[tournament]   mirage gap {g['algo']:15s} {g['gap_bps']:7.2f} bps [{g['lo']:.2f}, {g['hi']:.2f}]")
    return summary
