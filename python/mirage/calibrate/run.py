"""Calibration orchestrator: fits everything on the training days only and writes

* ``artifacts/calibration/calibration.json`` – market parameters, sizes, propagator, Hawkes
  and SMM summaries, data hash;
* ``artifacts/calibration/hawkes.json`` and ``propagator.json`` – full fit outputs;
* ``artifacts/calibration/sim_params.json`` – the ``sim`` overrides used by hybrid runs;
* ``artifacts/calibration/synthetic_params.json`` – the agent section for synthetic mode.
"""

from __future__ import annotations

import time
from typing import Any

import numpy as np
import polars as pl

from mirage.calibrate import events as E
from mirage.calibrate import hawkes as H
from mirage.calibrate import market as M
from mirage.calibrate import propagator as P
from mirage.calibrate import sizes as S
from mirage.calibrate.common import busy_windows, train_days
from mirage.calibrate.smm import params_to_sim, run_smm
from mirage.config import deep_merge
from mirage.data.load import data_hash, day_table
from mirage.fidelity.stats import record_from_data
from mirage.util import artifacts_dir, git_sha, write_json


def _log(msg: str) -> None:
    print(f"[calibrate] {msg}", flush=True)


def agent_sections(prof: dict[str, Any], rates: dict[str, float], sizes: dict[str, Any], market: dict[str, Any],
                   hawkes: dict[str, Any], smm_params: dict[str, float] | None) -> dict[str, Any]:
    """Synthetic-mode agent parameters. Rates/sizes come from the data, the rest from SMM."""
    ag = prof["sim"]["agents"]
    n_noise = max(1, int(ag["noise"]["count"]))
    n_mom = max(1, int(ag["momentum"]["count"]))
    tick = float(prof["instrument"]["tick_size"])
    mo_beta = float(np.mean(hawkes["beta"][:2]))
    sec = {
        "market_maker": {"sigma_ticks": market["sigma_usd_per_sqrt_s"] / tick},
        "momentum": {"mu": 0.01 / n_mom, "beta": mo_beta, "size_mu": sizes["mu"], "size_sigma": sizes["sigma"]},
        "noise": {"market_rate": rates["taker_per_s"] / n_noise, "limit_rate": rates["limit_per_s"] / n_noise,
                  "cancel_rate": rates["cancel_per_s"] / n_noise, "size_mu": sizes["mu"], "size_sigma": sizes["sigma"]},
    }
    if smm_params:
        sec = deep_merge(sec, params_to_sim(smm_params).get("agents", {}))
    return sec


def hybrid_agents(full: dict[str, Any], share: float) -> dict[str, Any]:
    """Agents for hybrid mode, which act on top of the replayed historical flow.

    The historical flow already contains all exogenous order flow, so exogenous noise
    traders are switched off (they would add volume the real market never had: with them
    the hybrid market traded ~1.55x the real volume). Only the endogenous, reactive agents
    remain (market makers and momentum traders), at a fixed share of the synthetic
    ecosystem, then scaled by rho inside the simulator."""
    out = deep_merge(full, {})
    out["noise"]["count"] = 0
    # momentum: both the baseline rate and the excitation per mid move scale with the share
    # (the replayed mid moves already carry the real market's own momentum response)
    out["momentum"]["alpha"] = full["momentum"]["alpha"] * share
    out["momentum"]["mu"] = full["momentum"]["mu"] * share
    if "quote_lots" in out["market_maker"]:
        out["market_maker"]["quote_lots"] = max(1, int(round(full["market_maker"]["quote_lots"] * share)))
    return out


def calibrate(prof: dict[str, Any]) -> dict[str, Any]:
    t_all = time.perf_counter()
    sym = prof["instrument"]["symbol"]
    tick = float(prof["instrument"]["tick_size"])
    lot = float(prof["instrument"]["lot_size"])
    cal = prof["calibration"]
    days = train_days(prof)
    out_dir = artifacts_dir() / "calibration"
    _log(f"training days {days}")

    bbo = {d: day_table(sym, d, "bbo") for d in days}
    trades = {d: day_table(sym, d, "trades") for d in days}
    takers = {d: E.taker_orders(trades[d]) for d in days}

    # ---- market parameters
    t0 = time.perf_counter()
    adv_lots = float(np.mean([M.daily_volume(trades[d]) for d in days]))
    vc = M.volume_curve([M.minute_volume(trades[d], d) for d in days])
    vols = [M.vol_stats(bbo[d], d, tick) for d in days]
    sd = [M.spread_depth(bbo[d]) for d in days]
    ti = [M.temp_impact(bbo[d], takers[d], tick, lot) for d in days]
    rs = [M.resilience(bbo[d], takers[d]) for d in days]
    market = {
        "adv_lots": adv_lots, "adv_btc": adv_lots * lot,
        "sigma_usd_per_sqrt_s": float(np.mean([v["sigma_usd_per_sqrt_s"] for v in vols])),
        "sigma_1m_log": float(np.mean([v["sigma_1m_log"] for v in vols])),
        "mid_mean_usd": float(np.mean([v["mid_mean_usd"] for v in vols])),
        **{k: float(np.mean([s[k] for s in sd])) for k in sd[0]},
        "temp_impact_usd_per_btc_per_btc": float(np.mean([x["temp_impact_usd_per_btc_per_btc"] for x in ti])),
        "temp_impact_large_orders": float(np.mean([x["temp_impact_large_orders"] for x in ti])),
        "resilience_s": float(np.mean([x["resilience_s"] for x in rs])),
        "refill_median_s": float(np.mean([x["refill_median_s"] for x in rs])),
        "refill_n": int(sum(x["refill_n"] for x in rs)),
    }
    _log(f"market params in {time.perf_counter() - t0:.1f}s: ADV {market['adv_btc']:.0f} BTC, "
         f"sigma {market['sigma_usd_per_sqrt_s']:.2f} USD/sqrt(s)")

    # ---- sizes
    all_tk = pl.concat([takers[d] for d in days])
    sizes = S.lognormal_fit(all_tk["qty"].to_numpy())

    # ---- day-average event rates
    t0 = time.perf_counter()
    secs = 86400.0 * len(days)
    touch = [E.touch_events(bbo[d], takers[d]) for d in days]
    rates = {
        "taker_per_s": all_tk.height / secs,
        "limit_per_s": sum(int((t["typ"] == E.LIMIT).sum()) for t in touch) / secs,
        "cancel_per_s": sum(int((t["typ"] == E.CANCEL).sum()) for t in touch) / secs,
    }
    _log(f"rates in {time.perf_counter() - t0:.1f}s: {rates}")

    # ---- propagator
    t0 = time.perf_counter()
    prop = P.calibrate([P.trade_series(bbo[d], takers[d]) for d in days], seconds=secs)
    write_json(out_dir / "propagator.json", prop)
    _log(f"propagator in {time.perf_counter() - t0:.1f}s: {prop['fit']} gamma={prop['gamma_sign_acf']:.3f} "
         f"delta={prop['delta']:.3f}")

    # ---- Hawkes
    t0 = time.perf_counter()
    hk = cal["hawkes"]
    rng = np.random.default_rng(int(cal["seed"]))
    wins = busy_windows(prof, days, int(hk["windows"]), float(hk["window_minutes"]), int(cal["seed"]), trades)
    streams = [E.hawkes_stream(bbo[d], trades[d], a, b, rng) for d, a, b in wins]
    fit = H.fit(streams, D=4, starts=int(hk["starts"]), seed=int(cal["seed"]))
    gof = H.goodness_of_fit(fit, streams)
    hawkes = {**H.to_dict(fit), "loglik_poisson": H.poisson_loglik(streams, 4), "gof": gof,
              "windows": [{"date": d, "t0": a, "t1": b} for d, a, b in wins], "jitter_seed": int(cal["seed"])}
    write_json(out_dir / "hawkes.json", hawkes)
    _log(f"hawkes in {time.perf_counter() - t0:.1f}s: n={fit.n_events} br={fit.branching_ratio:.3f} "
         f"ll={fit.loglik:.0f} vs poisson {hawkes['loglik_poisson']:.0f}")

    # ---- SMM (synthetic mode)
    t0 = time.perf_counter()
    sm = cal["smm"]
    impact = {"g0_ticks": prop["fit"]["g0_ticks"], "tau0_s": prop["tau0_s"], "beta": prop["fit"]["beta"],
              "delta": prop["delta"], "vbar_lots": prop["vbar_lots"]}
    base_agents = agent_sections(prof, rates, sizes, market, hawkes, None)
    fundamental = {"sigma_ticks": market["sigma_usd_per_sqrt_s"] / tick}
    base_sim = deep_merge(prof["sim"], {"agents": base_agents, "impact": impact, "fundamental": fundamental})
    smm_wins = busy_windows(prof, days, max(2, int(sm.get("windows", 3))), float(sm["window_minutes"]),
                            int(sm["seed"]), trades, busy_q=0.0)
    real_recs = [record_from_data(bbo[d], takers[d], a, b) for d, a, b in smm_wins]
    smm = run_smm(prof, base_sim, real_recs, trials=int(sm["trials"]), seed=int(sm["seed"]),
                  seeds_per_trial=int(sm.get("seeds_per_trial", 2)))
    smm["windows"] = [{"date": d, "t0": a, "t1": b} for d, a, b in smm_wins]
    write_json(out_dir / "smm.json", smm)
    _log(f"SMM in {time.perf_counter() - t0:.1f}s: distance {smm['best_distance']:.3f} params {smm['best_params']}")

    full_agents = agent_sections(prof, rates, sizes, market, hawkes, smm["best_params"])
    share = float(cal.get("hybrid_agent_share", 0.1))
    sim_params = {"sim": {"impact": impact, "react": {"resilience_s": market["resilience_s"]},
                          "agents": hybrid_agents(full_agents, share)}}
    write_json(out_dir / "sim_params.json", sim_params)
    fundamental = deep_merge(fundamental, params_to_sim(smm["best_params"]).get("fundamental", {}))
    write_json(out_dir / "synthetic_params.json", {"sim": {"agents": full_agents, "impact": impact,
                                                           "fundamental": fundamental}})

    calib = {
        "profile": prof["profile"], "symbol": sym, "train_days": days, "data_hash": data_hash(sym, days),
        "git_sha": git_sha(), "seed": int(cal["seed"]),
        "adv": {"lots": adv_lots, "btc": adv_lots * lot},
        "volume_curve": vc,
        "ac": {"sigma_usd_per_sqrt_s": market["sigma_usd_per_sqrt_s"],
               "temp_impact_usd_per_btc_per_btc": market["temp_impact_usd_per_btc_per_btc"]},
        "market": market, "rates": rates, "sizes": sizes,
        "propagator": {k: prop[k] for k in ("fit", "gamma_sign_acf", "beta_theory", "delta", "tau0_s", "vbar_lots",
                                            "trade_rate_per_s", "n_trades")},
        "hawkes": {k: hawkes[k] for k in ("mu", "alpha", "beta", "branching_ratio", "loglik", "loglik_poisson",
                                          "n_events", "converged")},
        "smm": {k: smm[k] for k in ("best_params", "best_distance", "best_moments", "real_moments", "trials")},
        "hybrid_agent_share": share,
        "wall_s": time.perf_counter() - t_all,
    }
    write_json(out_dir / "calibration.json", calib)
    _log(f"done in {calib['wall_s']:.1f}s -> {out_dir}")
    return calib


if __name__ == "__main__":  # pragma: no cover
    import sys

    from mirage.config import load_profile

    calibrate(load_profile(sys.argv[1] if len(sys.argv) > 1 else "small"))
