"""`mirage export-dashboard`: compact, downsampled JSON for the static dashboard.

Everything here is read from artifacts written by real runs, or produced by running the
simulator now (Order Book Theatre, RL action map). Nothing is typed in by hand."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from mirage.calibrate.common import NS, test_days
from mirage.data.l2approx import day_start_ns
from mirage.engine import BUY, ExecSpec, ExecutionSession
from mirage.util import REPO_ROOT, artifacts_dir, git_sha, read_json, write_json

OUT = REPO_ROOT / "dashboard" / "public" / "data"


def _r(x: Any, nd: int = 4) -> Any:
    """Round floats to ``nd`` decimals, keeping ``nd`` significant digits for small values."""
    if isinstance(x, float):
        if not np.isfinite(x):
            return None
        if x != 0.0 and abs(x) < 1.0:
            return float(f"{x:.{nd}g}")
        return round(x, nd)
    if isinstance(x, str):
        return _scrub(x)
    if isinstance(x, dict):
        return {k: _r(v, nd) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_r(v, nd) for v in x]
    if isinstance(x, (np.floating,)):
        return _r(float(x), nd)
    if isinstance(x, (np.integer,)):
        return int(x)
    return x


_ROOT = str(REPO_ROOT)
_HOME = str(Path.home())


def _scrub(s: str) -> str:
    """Published data never carries local absolute paths (they contain the user's name)."""
    if _ROOT in s:
        s = s.replace(_ROOT + "/", "").replace(_ROOT, ".")
    if _HOME in s:
        s = s.replace(_HOME, "~")
    return s


def _maybe(p: Path) -> Any:
    return read_json(p) if p.exists() else None


def theatre(prof: dict[str, Any], minutes: float = 10.0, levels: int = 40, step_ms: int = 500) -> dict[str, Any]:
    """Depth heatmaps for a 10-minute held-out window: historical replay (rho = 0, no order)
    vs counterfactual (rho = 1 with our VWAP order), with prints and our fills."""
    from mirage.algos import make_algo
    from mirage.engine import ExecContext

    d = test_days(prof)[0]
    t0 = day_start_ns(d) + int(prof["tournament"]["start_hours_utc"][0]) * 3600 * NS
    cal = read_json(artifacts_dir() / "calibration" / "calibration.json")
    size = float(prof["tournament"]["sizes_pct_adv"][0])
    qty = max(1, int(round(cal["adv"]["lots"] * size / 100.0)))
    horizon = minutes * 60
    out: dict[str, Any] = {"date": d, "t0": t0, "minutes": minutes, "levels": levels, "step_ms": step_ms,
                           "order": {"algo": "vwap", "side": "buy", "qty_lots": qty, "size_pct_adv": size}}
    for name, rho, q in (("historical", 0.0, 0), ("counterfactual", 1.0, qty)):
        spec = ExecSpec(date=d, t_start=t0, horizon_s=horizon, side=BUY, qty=q, rho=rho, seed=1, decision_s=10.0,
                        markout_s=())
        ses = ExecutionSession(prof, spec, record=True)
        arrival = ses.begin()
        algo = make_algo("vwap") if q > 0 else None
        if algo is not None:
            algo.reset(ExecContext(prof=prof, spec=spec, arrival_mid2=arrival))
        n_dec = ses.n_steps
        steps = int(horizon * 1000 / step_ms)
        per_dec = max(1, int(spec.decision_s * 1000 / step_ms))
        mids: list[float | None] = []
        bids: list[int | None] = []
        asks: list[int | None] = []
        heat_px0 = None
        frames: list[dict[str, Any] | None] = []
        for i in range(steps):
            t = t0 + i * step_ms * 1_000_000
            if algo is not None and i % per_dec == 0 and i // per_dec < n_dec:
                st = ses.state(i // per_dec)
                if st.remaining > 0:
                    algo.on_step(st, ses.gw, i // per_dec, n_dec)
            else:
                ses.sim.run_until(t)
            b, _, a, _ = ses.sim.market_l1()
            if b is None or a is None:
                frames.append(None)
                mids.append(None)
                bids.append(None)
                asks.append(None)
                continue
            if heat_px0 is None:
                heat_px0 = (b + a) // 2
            bp, bq = ses.sim.depth(0, levels, 7)
            ap, aq = ses.sim.depth(1, levels, 7)
            frames.append({"b": [[int(p) - heat_px0, int(x)] for p, x in zip(bp, bq, strict=False) if x > 0],
                           "a": [[int(p) - heat_px0, int(x)] for p, x in zip(ap, aq, strict=False) if x > 0]})
            mids.append((b + a) / 2 - heat_px0)
            bids.append(int(b) - heat_px0)
            asks.append(int(a) - heat_px0)
        res = ses.finish()
        pr = res.prints
        m = (pr["ts"] >= t0) & (pr["ts"] < t0 + int(horizon * NS))
        idx = np.nonzero(m)[0]
        if idx.size > 4000:
            idx = idx[np.linspace(0, idx.size - 1, 4000).astype(int)]
        trades = [[round((int(pr["ts"][j]) - t0) / 1e9, 3), int(pr["px"][j]) - (heat_px0 or 0), int(pr["qty"][j]),
                   int(pr["aggressor"][j]), int(pr["taker_cls"][j])] for j in idx]
        f = res.fills
        fills = [[round((int(f["ts"][j]) - t0) / 1e9, 3), int(f["px"][j]) - (heat_px0 or 0), int(f["qty"][j]),
                  bool(f["maker"][j])] for j in range(f["qty"].size) if f["ts"][j] < t0 + int(horizon * NS)]
        out[name] = {"px0": heat_px0, "frames": frames, "mid": mids, "bid": bids, "ask": asks, "trades": trades,
                     "fills": fills, "filled_lots": int(f["qty"].sum()), "market_hash": res.market_hash}
    out["tick"] = float(prof["instrument"]["tick_size"])
    return out


def rl_action_map(prof: dict[str, Any], episodes: int = 12) -> dict[str, Any] | None:
    """Action frequencies of the deployed policy by book state (spread x imbalance) on held-out days."""
    p = artifacts_dir() / "rl" / "summary.json"
    if not p.exists():
        return None
    from mirage.engine import run_execution
    from mirage.rl.env import N_ACTIONS
    from mirage.rl.policy_algo import RLAlgo
    from mirage.rl.train import eval_specs

    summ = read_json(p)
    specs = eval_specs(prof, test_days(prof), int(summ["qty_lots"]), n_seeds=1, base_seed=90_000)[:episodes]
    log: list[tuple[np.ndarray, int]] = []
    for sp in specs:
        algo = RLAlgo({"log": log})
        run_execution(prof, sp, algo, record=False)
    imb_edges = np.array([-1.01, -0.5, -0.15, 0.15, 0.5, 1.01])
    sp_edges = np.array([0, 1.5, 2.5, 5.5, 1e9])
    counts = np.zeros((sp_edges.size - 1, imb_edges.size - 1, N_ACTIONS))
    for obs, a in log:
        spread = obs[3] * 5.0
        imb = obs[4]
        i = int(np.clip(np.searchsorted(sp_edges, spread, side="right") - 1, 0, sp_edges.size - 2))
        j = int(np.clip(np.searchsorted(imb_edges, imb, side="right") - 1, 0, imb_edges.size - 2))
        counts[i, j, a] += 1
    return {"spread_bins": ["1", "2", "3-5", ">5"], "imbalance_bins": ["<-0.5", "-0.5..-0.15", "±0.15", "0.15..0.5", ">0.5"],
            "actions": ["wait", "1×passive", "1×touch", "1×cross", "2×passive", "2×touch", "2×cross"],
            "counts": counts.tolist(), "n_decisions": len(log), "episodes": len(specs)}


def export(prof: dict[str, Any], out_dir: Path | None = None, with_theatre: bool = True) -> dict[str, Any]:
    out_dir = out_dir or OUT
    out_dir.mkdir(parents=True, exist_ok=True)
    A = artifacts_dir()
    cal = _maybe(A / "calibration" / "calibration.json")
    fid = _maybe(A / "fidelity" / "report_card.json")
    tour = _maybe(A / "tournament" / "summary.json")
    rl = _maybe(A / "rl" / "summary.json")
    bench = _maybe(A / "bench" / "bench.json")
    dq = _maybe(A / "data_quality.json")
    hawkes = _maybe(A / "calibration" / "hawkes.json")
    prop = _maybe(A / "calibration" / "propagator.json")
    written = []

    def w(name: str, obj: Any) -> None:
        if obj is not None:
            write_json(out_dir / f"{name}.json", _r(obj))
            written.append(name)

    # overview
    kpi: dict[str, Any] = {"git_sha": git_sha(), "profile": prof.get("profile")}
    if bench:
        kpi["events_per_s"] = bench["replay_real_data"]["rho_1.0"]["events_per_s"]
    if fid:
        card = fid["card"]
        kpi["fidelity_pass"] = sum(v["status"] == "pass" for v in card.values())
        kpi["fidelity_total"] = len(card)
        kpi["certified"] = fid["certified"]
    if tour:
        r_hi = str(max(tour["rhos"]))
        kpi["best_algo"] = tour["ranking"][r_hi][0]["algo"]
        kpi["best_algo_rho"] = float(r_hi)
        gaps = tour["mirage_gap"]
        kpi["mirage_gap_bps_mean"] = float(np.mean([g["gap_bps"] for g in gaps]))
        kpi["n_runs"] = tour["n_runs"]
        kpi["stamp"] = tour["stamp"]
        kpi["determinism"] = _determinism(A)
    w("overview", {"kpi": kpi, "mirage_gap": tour["mirage_gap"] if tour else None})
    # tournament
    if tour:
        runs = pl.read_parquet(A / "tournament" / "runs.parquet")
        w("tournament", {k: tour[k] for k in ("table", "ranking", "mirage_gap", "by_size", "pairwise_rho_hi", "rhos",
                                                "algos", "stamp", "n_runs", "grid", "held_out_days", "events_per_s_per_core",
                                                "workers", "wall_s", "sim_events")})
        w("runs_sample", runs.select("algo", "rho", "size_pct_adv", "side", "start_hour", "seed", "cost_bps", "completion_bps", "is_bps",
                                     "spread_bps", "impact_bps", "timing_bps", "opportunity_bps", "fees_bps").to_dicts())
    # fidelity
    if fid:
        w("fidelity", {k: fid[k] for k in ("card", "synthetic_card", "certified", "series", "held_out_days", "segments")})
    # calibration
    if cal:
        w("calibration", {"calibration": cal, "hawkes": hawkes, "propagator": prop,
                          "smm": _maybe(A / "calibration" / "smm.json")})
    if rl:
        rl_out = dict(rl)
        rl_out["action_map"] = rl_action_map(prof)
        tour_ac = None
        if tour:
            tour_ac = [r for r in tour["table"] if r["algo"] in ("rl", "almgren_chriss", "twap")]
        rl_out["tournament_rows"] = tour_ac
        w("rl", rl_out)
    if bench:
        b = dict(bench)
        b["cpp"] = {**b["cpp"], "context": {k: v for k, v in b["cpp"].get("context", {}).items()
                                            if k not in ("host_name", "executable")}}
        w("bench", b)
    if dq:
        w("data_quality", dq)
    if with_theatre and cal:
        w("theatre", theatre(prof))
    cov, fuzz = _maybe(A / "coverage.json"), _maybe(A / "fuzz" / "summary.json")
    if cov or fuzz:
        w("quality", {"coverage": cov, "fuzz": fuzz})
    write_json(out_dir / "index.json", {"files": written, "git_sha": git_sha()})
    return {"written": written, "dir": str(out_dir)}


def _determinism(A: Path) -> dict[str, Any]:
    p = A / "determinism.json"
    return read_json(p) if p.exists() else {"status": "not_checked"}
