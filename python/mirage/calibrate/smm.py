"""Simulated method of moments for the agent ecosystem (synthetic mode), searched with Optuna.

The agents generate the whole market in synthetic mode, so this is where their free
parameters (market-maker risk aversion / arrival decay / quote size, noise depth profile,
momentum excitation) are pinned down. Rates and size distributions are not searched: they
come straight from the data (see run.py)."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import optuna

from mirage.config import deep_merge
from mirage.engine import make_sim
from mirage.fidelity.stats import MarketRecord, record_from_sim, smm_moments

NS = 10**9

# Weights: each moment is compared on a relative (or, for logs/ACF, absolute) scale.
WEIGHTS = {"spread_mean": 2.0, "log_depth_mean": 1.0, "vol_1s_bps": 1.0, "vol_60s_bps": 1.0, "kurt_10s": 0.5,
           "taker_rate": 0.5, "log_taker_size": 0.5, "absacf_10s_lag1": 0.5}
ABSOLUTE = {"log_depth_mean", "log_taker_size", "absacf_10s_lag1"}
RELATIVE = {"kurt_10s"}  # may be negative; everything else is compared as a log ratio

SPACE = {
    # BTC trades at a tiny tick relative to its volatility (sigma ~ 70 ticks/sqrt(s)), so the
    # Avellaneda-Stoikov inventory term gamma*sigma^2*tau needs very small gamma.
    "market_maker.gamma": (1e-7, 1e-1, True),
    "market_maker.k": (0.2, 20.0, True),
    "market_maker.horizon_s": (0.1, 30.0, True),
    "market_maker.quote_lots": (100.0, 20000.0, True),
    "market_maker.refresh_ms": (1.0, 300.0, True),
    "market_maker.inventory_unit_lots": (50.0, 50000.0, True),
    "market_maker.tox_sensitivity": (1e-4, 1.0, True),
    "noise.depth_p": (0.05, 0.9, False),
    # touch add/cancel rates in the data include market makers, so the noise share is searched
    "noise.limit_rate": (0.05, 60.0, True),
    "noise.cancel_rate": (0.05, 60.0, True),
    "momentum.alpha": (0.0, 0.9, False),
    "fundamental.jump_share": (0.0, 0.9, False),
    "fundamental.jump_rate": (0.001, 1.0, True),
}


def distance(sim_m: dict[str, float], real_m: dict[str, float]) -> tuple[float, dict[str, float]]:
    parts: dict[str, float] = {}
    for k, w in WEIGHTS.items():
        a, b = sim_m.get(k, float("nan")), real_m[k]
        if not (math.isfinite(a) and math.isfinite(b)):
            parts[k] = w * 4.0
            continue
        if k in ABSOLUTE:
            d = a - b
        elif k in RELATIVE:
            d = (a - b) / max(abs(b), 1e-9)
        else:
            d = math.log(max(a, 1e-9) / max(b, 1e-9))
        parts[k] = w * min(d * d, 4.0)
    return float(sum(parts.values())), parts


def params_to_sim(p: dict[str, float]) -> dict[str, Any]:
    """Flat ``section.name`` search parameters -> nested ``sim`` overrides."""
    out: dict[str, Any] = {}
    for key, v in p.items():
        sec, name = key.split(".")
        val = int(round(v)) if name in ("quote_lots",) else float(v)
        if sec == "fundamental":
            out.setdefault("fundamental", {})[name] = val
        else:
            out.setdefault("agents", {}).setdefault(sec, {})[name] = val
    return out


def simulate_synthetic(prof: dict[str, Any], sim_section: dict[str, Any], start_mid_ticks: float, seconds: float,
                       seed: int, warmup_s: float = 120.0) -> MarketRecord:
    over = deep_merge(sim_section, {"synthetic_mid": int(round(start_mid_ticks))})
    sim = make_sim({**prof, "sim": over}, seed=seed, rho=1.0, mode="synthetic", calibrated=False)
    t_w = int(warmup_s * NS)
    t1 = t_w + int(seconds * NS)
    sim.start(0)
    sim.run_until(t1)
    return record_from_sim(sim.mids(), sim.prints(), t_w, t1)


def run_smm(prof: dict[str, Any], base_sim: dict[str, Any], real_recs: list[MarketRecord], trials: int, seed: int,
            seeds_per_trial: int = 2) -> dict[str, Any]:
    real_m = smm_moments(real_recs)
    start_mids = [float(np.nanmean(r.mid[:5])) for r in real_recs]
    seconds = real_recs[0].seconds

    def evaluate(p: dict[str, float]) -> tuple[float, dict[str, float], dict[str, float]]:
        sec = deep_merge(base_sim, params_to_sim(p))
        recs = [simulate_synthetic(prof, sec, start_mids[i % len(start_mids)], seconds, seed=1000 * seed + i)
                for i in range(seeds_per_trial)]
        m = smm_moments(recs)
        d, parts = distance(m, real_m)
        return d, m, parts

    def objective(trial: optuna.Trial) -> float:
        p = {k: trial.suggest_float(k, lo, hi, log=lg) for k, (lo, hi, lg) in SPACE.items()}
        d, m, parts = evaluate(p)
        trial.set_user_attr("moments", m)
        trial.set_user_attr("parts", parts)
        return d

    optuna.logging.set_verbosity(optuna.logging.WARNING)
    study = optuna.create_study(direction="minimize", sampler=optuna.samplers.TPESampler(seed=seed, n_startup_trials=8))
    study.optimize(objective, n_trials=trials, n_jobs=1)
    best = study.best_trial
    return {
        "best_params": best.params, "best_distance": best.value, "best_moments": best.user_attrs["moments"],
        "best_parts": best.user_attrs["parts"], "real_moments": real_m, "trials": trials,
        "seeds_per_trial": seeds_per_trial, "window_seconds": seconds,
        "history": [{"number": t.number, "value": t.value, "params": t.params} for t in study.trials],
        "space": {k: list(v) for k, v in SPACE.items()}, "weights": WEIGHTS,
    }
