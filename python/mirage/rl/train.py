"""Train PPO policies (one per seed) on the training days, select a seed on a training-day
validation set, and evaluate every seed on held-out days against TWAP on identical specs.

The held-out days are only used for the final evaluation; seed selection never sees them."""

from __future__ import annotations

import time
from typing import Any

import numpy as np
import torch

from mirage.algos import make_algo
from mirage.calibrate.common import NS, test_days, train_days
from mirage.data.l2approx import day_start_ns
from mirage.engine import BUY, SELL, ExecSpec, run_execution
from mirage.rl.env import ExecEnv
from mirage.rl.policy_algo import RLAlgo
from mirage.rl.ppo import PPOConfig, train
from mirage.tournament.tca import tca
from mirage.util import artifacts_dir, git_sha, read_json, write_json


def eval_specs(prof: dict[str, Any], days: list[str], qty: int, n_seeds: int, base_seed: int,
               hours: list[int] | None = None) -> list[ExecSpec]:
    rl = prof["rl"]
    hours = hours or [int(h) for h in prof["tournament"]["start_hours_utc"]]
    out = []
    for d in days:
        for h in hours:
            for side in (BUY, SELL):
                for rho in prof["tournament"]["rhos"]:
                    for s in range(n_seeds):
                        out.append(ExecSpec(date=d, t_start=day_start_ns(d) + h * 3600 * NS,
                                            horizon_s=float(rl["episode_minutes"]) * 60, side=side, qty=qty,
                                            rho=float(rho), seed=base_seed + s, decision_s=float(rl["decision_s"]),
                                            markout_s=()))
    return out


def evaluate(prof: dict[str, Any], specs: list[ExecSpec], algo_fn) -> list[float]:
    out = []
    for sp in specs:
        r = run_execution(prof, sp, algo_fn(), record=False)
        out.append(float(tca(r)["cost_bps"]))
    return out


def run_training(prof: dict[str, Any], log=print) -> dict[str, Any]:
    t_all = time.perf_counter()
    rl = prof["rl"]
    tr, te = train_days(prof), test_days(prof)
    cal = read_json(artifacts_dir() / "calibration" / "calibration.json")
    adv = float(cal["adv"]["lots"])
    qty = max(1, int(round(adv * float(rl["size_pct_adv"]) / 100.0)))
    cfg = PPOConfig(total_steps=int(rl["total_steps"]), lr=float(rl["lr"]), hidden=int(rl["hidden"]),
                    rollout=int(rl.get("rollout", 2048)), minibatch=min(256, int(rl.get("rollout", 2048))))
    out_dir = artifacts_dir() / "rl"
    out_dir.mkdir(parents=True, exist_ok=True)
    log(f"[rl] train days {tr}, held-out {te}, qty {qty} lots ({rl['size_pct_adv']}% ADV)")
    # validation on training days at hours not used by the held-out grid
    val = eval_specs(prof, tr, qty, n_seeds=1, base_seed=777, hours=[int(h) for h in rl.get("val_hours_utc", [5, 12, 19])])
    test = eval_specs(prof, te, qty, n_seeds=int(rl.get("eval_seeds", 3)), base_seed=50_000)
    seeds_out: list[dict[str, Any]] = []
    for seed in rl["seeds"]:
        seed = int(seed)
        def env_fn(s: int = seed) -> ExecEnv:
            return ExecEnv(prof, tr, adv, seed=s)

        net, hist = train(env_fn, cfg, seed=seed, log=log)
        torch.save({"state_dict": net.state_dict(), "hidden": cfg.hidden, "seed": seed}, out_dir / f"policy_seed{seed}.pt")
        v = evaluate(prof, val, lambda n=net: RLAlgo({"net": n}))
        t = evaluate(prof, test, lambda n=net: RLAlgo({"net": n}))
        seeds_out.append({"seed": seed, "history": hist, "val_is_bps": float(np.mean(v)), "test_is_bps": float(np.mean(t)),
                          "test_is": t})
        log(f"[rl] seed {seed}: validation cost {np.mean(v):.2f} bps, held-out cost {np.mean(t):.2f} bps")
    twap_val = evaluate(prof, val, lambda: make_algo("twap"))
    twap_test = evaluate(prof, test, lambda: make_algo("twap"))
    best = min(seeds_out, key=lambda s: float(s["val_is_bps"]))
    diffs = np.array(best["test_is"]) - np.array(twap_test)
    rng = np.random.default_rng(0)
    boots = [float(np.mean(rng.choice(diffs, diffs.size))) for _ in range(2000)]
    summary = {
        "profile": prof["profile"], "git_sha": git_sha(), "train_days": tr, "held_out_days": te, "qty_lots": qty,
        "selected_seed": best["seed"], "selection": "lowest mean cost on the training-day validation set",
        "metric": "cost_bps (IS + completion cost)",
        "seeds": seeds_out, "twap_val_is_bps": float(np.mean(twap_val)), "twap_test_is_bps": float(np.mean(twap_test)),
        "twap_test_is": twap_test,
        "rl_minus_twap_test_bps": {"mean": float(diffs.mean()), "ci95": [float(np.quantile(boots, 0.025)),
                                                                        float(np.quantile(boots, 0.975))]},
        "n_test_episodes": len(test), "ppo": cfg.__dict__, "wall_s": time.perf_counter() - t_all,
    }
    write_json(out_dir / "summary.json", summary)
    log(f"[rl] selected seed {best['seed']}; held-out RL-TWAP {diffs.mean():.2f} bps "
        f"[{summary['rl_minus_twap_test_bps']['ci95'][0]:.2f}, {summary['rl_minus_twap_test_bps']['ci95'][1]:.2f}]")
    return summary
