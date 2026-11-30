"""Deploy a trained PPO policy as an execution algo inside the tournament."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import torch

from mirage.engine import ExecContext, Gateway, MarketState
from mirage.rl.env import N_ACTIONS, OBS_DIM, apply_action, force_complete, observe
from mirage.rl.ppo import ActorCritic
from mirage.util import artifacts_dir, read_json


def policy_path(seed: int | None = None) -> Path:
    d = artifacts_dir() / "rl"
    if seed is None:
        seed = int(read_json(d / "summary.json")["selected_seed"])
    return d / f"policy_seed{seed}.pt"


def load_policy(seed: int | None = None) -> ActorCritic:
    p = policy_path(seed)
    blob = torch.load(p, map_location="cpu", weights_only=False)
    net = ActorCritic(OBS_DIM, N_ACTIONS, int(blob["hidden"]))
    net.load_state_dict(blob["state_dict"])
    net.eval()
    return net


class RLAlgo:
    name = "rl"

    def __init__(self, params: dict[str, Any] | None = None):
        self.params = params or {}
        self.net = self.params.get("net") or load_policy(self.params.get("seed"))

    def reset(self, ctx: ExecContext) -> None:
        self.ctx = ctx
        sp = ctx.spec
        self.X, self.side, self.rho = sp.qty, sp.side, sp.rho
        self.arrival = ctx.arrival_mid2
        from mirage.algos.base import calibration_value

        adv = float(calibration_value("adv", {}).get("lots", 0.0)) or 1.0
        self.vol_rate = adv / 86400.0 * sp.decision_s
        self.prev_mid2: int | None = None

    def on_step(self, st: MarketState, gw: Gateway, k: int, n: int) -> None:
        if k == n - 1:
            force_complete(st, gw, self.side)
            return
        obs = observe(st, k, n, self.X, self.side, self.arrival, self.prev_mid2, self.vol_rate, self.rho)
        a = self.net.act(obs, greedy=True)
        if "log" in self.params:
            self.params["log"].append((obs, a))
        apply_action(a, st, gw, self.X, n, self.side)
        self.prev_mid2 = st.mid2
