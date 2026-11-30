"""Fidelity certification: stylized facts of the simulator vs real data on held-out days,
graded against the pre-registered thresholds in docs/design/08_fidelity_thresholds.md.

Hybrid card (gating): hybrid mode, rho = 1, agents on, no strategy, contiguous segments
covering the held-out days. Synthetic card (informational): agents only.
"""

from __future__ import annotations

import time
from typing import Any

import numpy as np
from scipy import stats

from mirage.calibrate import events as E
from mirage.calibrate.common import NS, test_days
from mirage.config import deep_merge
from mirage.data.l2approx import day_start_ns
from mirage.data.load import data_hash, day_table
from mirage.engine import BUY, SELL, ExecSpec, run_execution
from mirage.fidelity import stats as FS
from mirage.util import artifacts_dir, git_sha, read_json, write_json

# ---------------------------------------------------------------- pre-registered thresholds
# Mirrors docs/design/08 exactly. Do not loosen (see the note's changelog rule).
FACTS = {
    "fat_tails": {"critical": True}, "vol_clustering": {"critical": True}, "no_linear_acf": {"critical": True},
    "sign_long_memory": {"critical": False}, "sqrt_impact": {"critical": False}, "spread": {"critical": True},
    "depth": {"critical": False}, "seasonality": {"critical": False},
}


def grade_fat_tails(sim_k: float, real_k: float, sim_a: float, real_a: float) -> str:
    ratio = sim_k / real_k if real_k not in (0.0,) and np.isfinite(real_k) else float("nan")
    da = abs(sim_a - real_a)
    if not (np.isfinite(ratio) and np.isfinite(da)):
        return "fail"
    if 0.5 <= ratio <= 2.0 and da <= 1.0:
        return "pass"
    return "warn" if 0.25 <= ratio <= 4.0 else "fail"


def grade_vol_clustering(sim_m: float, real_m: float) -> str:
    d = abs(sim_m - real_m)
    if not np.isfinite(d):
        return "fail"
    if sim_m > 0 and real_m > 0 and d <= 0.10:
        return "pass"
    return "warn" if d <= 0.20 else "fail"


def grade_no_linear_acf(sim_m: float, real_m: float) -> str:
    if not np.isfinite(sim_m):
        return "fail"
    if sim_m <= max(0.05, 2.0 * real_m):
        return "pass"
    return "warn" if sim_m <= 0.10 else "fail"


def grade_sign_memory(sim_g: float, real_g: float) -> str:
    d = abs(sim_g - real_g)
    if not np.isfinite(d):
        return "fail"
    return "pass" if d <= 0.25 else ("warn" if d <= 0.5 else "fail")


def grade_sqrt_impact(exp: float) -> str:
    if not np.isfinite(exp):
        return "fail"
    if 0.3 <= exp <= 0.7:
        return "pass"
    return "warn" if 0.2 <= exp <= 0.85 else "fail"


def grade_spread(w1: float) -> str:
    return "pass" if w1 <= 0.5 else ("warn" if w1 <= 1.5 else "fail")


def grade_depth(w1_rel: float) -> str:
    return "pass" if w1_rel <= 0.25 else ("warn" if w1_rel <= 0.5 else "fail")


def grade_seasonality(r_vol: float, r_sig: float) -> str:
    lo = min(r_vol, r_sig)
    if not np.isfinite(lo):
        return "fail"
    return "pass" if lo >= 0.8 else ("warn" if lo >= 0.5 else "fail")


# ---------------------------------------------------------------- statistics on records
def hourly_profiles(recs: list[FS.MarketRecord]) -> tuple[np.ndarray, np.ndarray]:
    """Hour-of-day traded volume and 1-min realised volatility (NaN where not covered)."""
    vol = np.zeros(24)
    sig_sum = np.zeros(24)
    sig_n = np.zeros(24)
    for r in recs:
        d0 = r.t0 - (r.t0 % (86400 * NS))
        h = ((r.tk_ts - d0) // (3600 * NS)).astype(int) % 24
        vol += np.bincount(h, weights=r.tk_qty.astype(np.float64), minlength=24)
        m = r.mid[::60]
        t = r.t0 + np.arange(m.size) * 60 * NS
        ok = np.isfinite(m[1:]) & np.isfinite(m[:-1]) & (m[:-1] > 0)
        ret = np.zeros(m.size - 1)
        ret[ok] = np.log(m[1:][ok] / m[:-1][ok])
        hh = ((t[1:] - d0) // (3600 * NS)).astype(int) % 24
        np.add.at(sig_sum, hh[ok], ret[ok] ** 2)
        np.add.at(sig_n, hh[ok], 1)
    with np.errstate(invalid="ignore", divide="ignore"):
        sig = np.sqrt(sig_sum / sig_n)
    vol[sig_n == 0] = np.nan
    return vol, sig


def facts(recs: list[FS.MarketRecord]) -> dict[str, Any]:
    r1m = [FS.returns(r, 60) for r in recs]
    pooled = np.concatenate(r1m) if r1m else np.zeros(0)
    abs_acf = FS.pooled_acf([np.abs(x) for x in r1m], 100)
    lin_acf = FS.pooled_acf(r1m, 20)
    gamma, sacf = FS.sign_acf_exponent([r.tk_sign for r in recs])
    spread = np.concatenate([r.spread for r in recs])
    depth = np.concatenate([r.depth for r in recs])
    hv, hs = hourly_profiles(recs)
    p = np.linspace(0.005, 0.995, 199)
    return {
        "n_returns_1m": int(pooled.size), "excess_kurtosis": FS.excess_kurtosis(pooled), "hill_alpha": FS.hill_alpha(pooled),
        "abs_acf": abs_acf.tolist(), "abs_acf_mean": float(np.nanmean(abs_acf)),
        "lin_acf": lin_acf.tolist(), "lin_acf_mean_abs": float(np.nanmean(np.abs(lin_acf))),
        "sign_gamma": gamma, "sign_acf": sacf.tolist(),
        "spread": spread[np.isfinite(spread)], "depth": depth[np.isfinite(depth)],
        "hourly_volume": hv.tolist(), "hourly_sigma": hs.tolist(),
        "return_quantiles": (np.quantile(pooled / pooled.std(), p).tolist() if pooled.size > 10 else []),
        "quantile_p": p.tolist(),
    }


def _hist(x: np.ndarray, edges: np.ndarray) -> list[float]:
    h, _ = np.histogram(x, bins=edges)
    return (h / max(1, h.sum())).tolist()


def compare(sim: dict[str, Any], real: dict[str, Any], impact: dict[str, Any] | None) -> dict[str, Any]:
    out: dict[str, Any] = {}
    out["fat_tails"] = {"sim_kurtosis": sim["excess_kurtosis"], "real_kurtosis": real["excess_kurtosis"],
                        "kurtosis_ratio": sim["excess_kurtosis"] / real["excess_kurtosis"] if real["excess_kurtosis"] else float("nan"),
                        "sim_hill": sim["hill_alpha"], "real_hill": real["hill_alpha"],
                        "status": grade_fat_tails(sim["excess_kurtosis"], real["excess_kurtosis"], sim["hill_alpha"],
                                                  real["hill_alpha"])}
    out["vol_clustering"] = {"sim": sim["abs_acf_mean"], "real": real["abs_acf_mean"],
                             "lags": int(np.sum(np.isfinite(sim["abs_acf"]))),
                             "status": grade_vol_clustering(sim["abs_acf_mean"], real["abs_acf_mean"])}
    out["no_linear_acf"] = {"sim": sim["lin_acf_mean_abs"], "real": real["lin_acf_mean_abs"],
                            "status": grade_no_linear_acf(sim["lin_acf_mean_abs"], real["lin_acf_mean_abs"])}
    out["sign_long_memory"] = {"sim_gamma": sim["sign_gamma"], "real_gamma": real["sign_gamma"],
                               "status": grade_sign_memory(sim["sign_gamma"], real["sign_gamma"])}
    if impact is not None:
        out["sqrt_impact"] = {"exponent": impact["exponent"], "status": grade_sqrt_impact(impact["exponent"]),
                              "points": impact["points"]}
    else:
        out["sqrt_impact"] = {"exponent": float("nan"), "status": "not_evaluated"}
    w1 = float(stats.wasserstein_distance(sim["spread"], real["spread"]))
    edges = np.arange(0.5, 21.5, 1.0)
    out["spread"] = {"w1_ticks": w1, "sim_mean": float(sim["spread"].mean()), "real_mean": float(real["spread"].mean()),
                     "hist_edges": edges.tolist(), "sim_hist": _hist(sim["spread"], edges),
                     "real_hist": _hist(real["spread"], edges), "status": grade_spread(w1)}
    mreal = float(real["depth"].mean())
    w1d = float(stats.wasserstein_distance(sim["depth"], real["depth"])) / mreal
    qe = np.quantile(real["depth"], np.linspace(0, 0.99, 31))
    out["depth"] = {"w1_rel": w1d, "sim_mean": float(sim["depth"].mean()), "real_mean": mreal,
                    "hist_edges": qe.tolist(), "sim_hist": _hist(sim["depth"], qe), "real_hist": _hist(real["depth"], qe),
                    "status": grade_depth(w1d)}
    hv_s, hv_r = np.asarray(sim["hourly_volume"]), np.asarray(real["hourly_volume"])
    hs_s, hs_r = np.asarray(sim["hourly_sigma"]), np.asarray(real["hourly_sigma"])
    ok = np.isfinite(hv_s) & np.isfinite(hv_r) & np.isfinite(hs_s) & np.isfinite(hs_r)
    if ok.sum() >= 6:
        rv = float(np.corrcoef(hv_s[ok], hv_r[ok])[0, 1])
        rs = float(np.corrcoef(hs_s[ok], hs_r[ok])[0, 1])
        out["seasonality"] = {"corr_volume": rv, "corr_sigma": rs, "hours": int(ok.sum()),
                              "status": grade_seasonality(rv, rs)}
    else:
        out["seasonality"] = {"corr_volume": float("nan"), "corr_sigma": float("nan"), "hours": int(ok.sum()),
                              "status": "not_evaluated"}
    for k, v in out.items():
        v["critical"] = FACTS[k]["critical"]
    return out


def certified(card: dict[str, Any]) -> bool:
    return not any(v["critical"] and v["status"] == "fail" for v in card.values())


# ---------------------------------------------------------------- runs
def segments(prof: dict[str, Any], days: list[str]) -> list[tuple[str, int, int]]:
    hours = float(prof["fidelity"].get("segment_hours", 6))
    out = []
    for d in days:
        d0 = day_start_ns(d)
        t = d0 + 120 * NS  # leave room for the warm-up inside the day file
        while t < d0 + 86400 * NS - 60 * NS:
            t1 = min(t + int(hours * 3600 * NS), d0 + 86400 * NS - 60 * NS)
            out.append((d, t, t1))
            t = t1
    return out


def run_market(prof: dict[str, Any], date: str, t0: int, t1: int, seed: int, rho: float = 1.0):
    spec = ExecSpec(date=date, t_start=t0, horizon_s=(t1 - t0) / NS, side=BUY, qty=0, rho=rho, seed=seed,
                    markout_s=())
    return run_execution(prof, spec, None)


def metaorder_impact(prof: dict[str, Any], days: list[str], adv_lots: float, log=print) -> dict[str, Any]:
    from mirage.algos import make_algo

    mo = prof["fidelity"]["metaorder"]
    horizon = float(mo["horizon_minutes"]) * 60
    starts = [int(h) for h in mo.get("start_hours_utc", [3, 8, 13, 18])]
    pts: dict[float, list[float]] = {}
    for d in days:
        d0 = day_start_ns(d)
        for h in starts:
            t0 = d0 + h * 3600 * NS
            for seed in range(int(mo["seeds"])):
                for side in (BUY, SELL):
                    base = None
                    for pct in mo["sizes_pct_adv"]:
                        qty = max(1, int(round(adv_lots * pct / 100.0)))
                        spec = ExecSpec(date=d, t_start=t0, horizon_s=horizon, side=side, qty=qty, rho=1.0,
                                        seed=1000 + seed, decision_s=10.0, markout_s=())
                        if base is None:
                            b = run_execution(prof, ExecSpec(**{**spec.__dict__, "qty": 0}), None, record=False)
                            base = b.end_mid2
                        r = run_execution(prof, spec, make_algo("twap", {"jitter": 0.0}), record=False)
                        s = 1.0 if side == BUY else -1.0
                        imp = s * (r.end_mid2 - base) / base * 1e4  # bps, relative to the no-trade run
                        pts.setdefault(float(pct), []).append(float(imp))
    xs = np.array(sorted(pts))
    ys = np.array([np.mean(pts[x]) for x in xs])
    ses = np.array([np.std(pts[x], ddof=1) / np.sqrt(len(pts[x])) if len(pts[x]) > 1 else np.nan for x in xs])
    ok = ys > 0
    exp = float(np.polyfit(np.log(xs[ok]), np.log(ys[ok]), 1)[0]) if ok.sum() >= 3 else float("nan")
    return {"exponent": exp, "points": [{"pct_adv": float(x), "impact_bps": float(y), "se": float(e), "n": len(pts[x])}
                                        for x, y, e in zip(xs, ys, ses, strict=False)], "horizon_s": horizon}


def real_records(sym: str, segs: list[tuple[str, int, int]]) -> list[FS.MarketRecord]:
    recs = []
    for d, a, b in segs:
        bbo = day_table(sym, d, "bbo")
        tk = E.taker_orders(day_table(sym, d, "trades"))
        recs.append(FS.record_from_data(bbo, tk, a, b))
    return recs


def synthetic_records(prof: dict[str, Any], real: list[FS.MarketRecord], seed: int) -> list[FS.MarketRecord]:
    from mirage.calibrate.smm import simulate_synthetic

    p = artifacts_dir() / "calibration" / "synthetic_params.json"
    sec = deep_merge(prof["sim"], read_json(p)["sim"]) if p.exists() else prof["sim"]
    out = []
    for i, r in enumerate(real):
        m0 = float(np.nanmean(r.mid[:5]))
        out.append(simulate_synthetic(prof, sec, m0, min(r.seconds, 3 * 3600.0), seed=seed + i))
    return out


def _strip(f: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in f.items() if k not in ("spread", "depth")}


def run_fidelity(prof: dict[str, Any], log=print) -> dict[str, Any]:
    t_all = time.perf_counter()
    sym = prof["instrument"]["symbol"]
    days = test_days(prof)
    seed = int(prof["fidelity"]["seed"])
    segs = segments(prof, days)
    log(f"[fidelity] held-out days {days}, {len(segs)} segments")
    real = real_records(sym, segs)
    sim_recs = []
    wall_sim = 0.0
    for i, (d, a, b) in enumerate(segs):
        res = run_market(prof, d, a, b, seed=seed + i)
        wall_sim += res.wall_s
        sim_recs.append(FS.record_from_sim(res.mids, res.prints, a, b))
        log(f"[fidelity]   segment {i}: {d} {(b - a) / 3.6e12:.1f} h simulated in {res.wall_s:.1f}s")
    f_real, f_sim = facts(real), facts(sim_recs)
    cal = artifacts_dir() / "calibration" / "calibration.json"
    adv = read_json(cal)["adv"]["lots"] if cal.exists() else float(np.sum([r.tk_qty.sum() for r in real]) / len(days))
    t0 = time.perf_counter()
    impact = metaorder_impact(prof, days, adv, log)
    log(f"[fidelity] metaorder impact exponent {impact['exponent']:.3f} ({time.perf_counter() - t0:.1f}s)")
    card = compare(f_sim, f_real, impact)
    t0 = time.perf_counter()
    syn = synthetic_records(prof, real[: max(1, int(prof["fidelity"].get("synthetic_segments", 2)))], seed + 100)
    f_syn = facts(syn)
    f_real_syn = facts(real[: len(syn)])
    card_syn = compare(f_syn, f_real_syn, None)
    log(f"[fidelity] synthetic card in {time.perf_counter() - t0:.1f}s")
    out = {
        "profile": prof["profile"], "symbol": sym, "held_out_days": days, "data_hash": data_hash(sym, days),
        "git_sha": git_sha(), "seed": seed, "mode": "hybrid", "rho": 1.0,
        "segments": [{"date": d, "t0": a, "t1": b} for d, a, b in segs],
        "card": card, "certified": certified(card),
        "synthetic_card": card_syn, "synthetic_note": "informational only; does not gate the tournament",
        "series": {"real": _strip(f_real), "sim": _strip(f_sim), "synthetic": _strip(f_syn)},
        "thresholds_doc": "docs/design/08_fidelity_thresholds.md",
        "sim_wall_s": wall_sim, "wall_s": time.perf_counter() - t_all,
    }
    write_json(artifacts_dir() / "fidelity" / "report_card.json", out)
    log(f"[fidelity] certified={out['certified']} in {out['wall_s']:.1f}s")
    for k, v in card.items():
        log(f"[fidelity]   {k:18s} {v['status']:14s} {'(critical)' if v['critical'] else ''}")
    return out


def require_certified(force: bool = False) -> dict[str, Any]:
    """Gate used by the tournament: raises unless the hybrid card is certified (or forced)."""
    p = artifacts_dir() / "fidelity" / "report_card.json"
    if not p.exists():
        if force:
            return {"certified": False, "stamp": "UNCERTIFIED", "reason": "no fidelity report"}
        raise RuntimeError("no fidelity report card: run `mirage fidelity` first (or pass --force)")
    rc = read_json(p)
    if rc["certified"]:
        return {"certified": True, "stamp": "CERTIFIED", "git_sha": rc.get("git_sha")}
    failed = [k for k, v in rc["card"].items() if v["critical"] and v["status"] == "fail"]
    if not force:
        raise RuntimeError(f"fidelity certification failed on critical facts {failed}; pass --force to run anyway "
                           "(results will be stamped UNCERTIFIED)")
    return {"certified": False, "stamp": "UNCERTIFIED", "failed": failed}


__all__ = ["run_fidelity", "require_certified", "compare", "facts", "SELL"]
