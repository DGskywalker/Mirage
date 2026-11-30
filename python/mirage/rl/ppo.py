"""Minimal, deterministic PPO (clipped objective, GAE) in PyTorch for a discrete action space."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import numpy as np
import torch
from torch import nn


class ActorCritic(nn.Module):
    def __init__(self, obs_dim: int, n_actions: int, hidden: int = 64):
        super().__init__()
        self.body = nn.Sequential(nn.Linear(obs_dim, hidden), nn.Tanh(), nn.Linear(hidden, hidden), nn.Tanh())
        self.pi = nn.Linear(hidden, n_actions)
        self.v = nn.Linear(hidden, 1)
        for m in self.modules():
            if isinstance(m, nn.Linear):
                nn.init.orthogonal_(m.weight, gain=np.sqrt(2))
                nn.init.zeros_(m.bias)
        nn.init.orthogonal_(self.pi.weight, gain=0.01)
        nn.init.orthogonal_(self.v.weight, gain=1.0)

    def forward(self, x: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        h = self.body(x)
        return self.pi(h), self.v(h).squeeze(-1)

    @torch.no_grad()
    def act(self, obs: np.ndarray, greedy: bool = True, gen: torch.Generator | None = None) -> int:
        logits, _ = self(torch.as_tensor(obs, dtype=torch.float32).unsqueeze(0))
        if greedy:
            return int(torch.argmax(logits, dim=-1).item())
        p = torch.softmax(logits, dim=-1)
        return int(torch.multinomial(p, 1, generator=gen).item())


@dataclass
class PPOConfig:
    total_steps: int = 40000
    rollout: int = 2048
    epochs: int = 6
    minibatch: int = 256
    gamma: float = 1.0
    lam: float = 0.95
    clip: float = 0.2
    lr: float = 3e-4
    ent: float = 0.01
    vf: float = 0.5
    max_grad: float = 0.5
    hidden: int = 64
    reward_scale: float = 0.1


def train(env_fn: Callable[[], Any], cfg: PPOConfig, seed: int, log: Callable[[str], None] = print) -> tuple[ActorCritic, list[dict[str, float]]]:
    torch.manual_seed(seed)
    np.random.seed(seed)  # noqa: NPY002 - seeds any third-party code using the legacy global RNG
    torch.use_deterministic_algorithms(True)
    torch.set_num_threads(1)
    env = env_fn()
    obs_dim, n_act = env.observation_space.shape[0], env.action_space.n
    net = ActorCritic(obs_dim, n_act, cfg.hidden)
    opt = torch.optim.Adam(net.parameters(), lr=cfg.lr, eps=1e-5)
    gen = torch.Generator().manual_seed(seed)
    obs, _ = env.reset(seed=seed)
    history: list[dict[str, float]] = []
    ep_ret, ep_rets = 0.0, []
    steps = 0
    t0 = time.perf_counter()
    while steps < cfg.total_steps:
        B = cfg.rollout
        O = np.zeros((B, obs_dim), np.float32)
        A = np.zeros(B, np.int64)
        R = np.zeros(B, np.float32)
        D = np.zeros(B, np.float32)
        V = np.zeros(B + 1, np.float32)
        LP = np.zeros(B, np.float32)
        for i in range(B):
            with torch.no_grad():
                logits, v = net(torch.as_tensor(obs).unsqueeze(0))
                dist = torch.distributions.Categorical(logits=logits)
                a = torch.multinomial(torch.softmax(logits, -1), 1, generator=gen).squeeze(-1)
                LP[i] = float(dist.log_prob(a).item())
            O[i], A[i], V[i] = obs, int(a.item()), float(v.item())
            obs, r, term, trunc, _ = env.step(int(a.item()))
            R[i] = r * cfg.reward_scale
            ep_ret += r
            D[i] = float(term or trunc)
            if term or trunc:
                ep_rets.append(ep_ret)
                ep_ret = 0.0
                obs, _ = env.reset()
        with torch.no_grad():
            V[B] = float(net(torch.as_tensor(obs).unsqueeze(0))[1].item())
        adv = np.zeros(B, np.float32)
        last = 0.0
        for i in reversed(range(B)):
            nonterm = 1.0 - D[i]
            delta = R[i] + cfg.gamma * V[i + 1] * nonterm - V[i]
            last = delta + cfg.gamma * cfg.lam * nonterm * last
            adv[i] = last
        ret = adv + V[:B]
        to = lambda x: torch.as_tensor(x)  # noqa: E731
        tO, tA, tLP, tADV, tRET = to(O), to(A), to(LP), to(adv), to(ret)
        idx = np.arange(B)
        rng = np.random.default_rng(seed + steps)
        for _ in range(cfg.epochs):
            rng.shuffle(idx)
            for s in range(0, B, cfg.minibatch):
                mb = idx[s: s + cfg.minibatch]
                logits, v = net(tO[mb])
                dist = torch.distributions.Categorical(logits=logits)
                lp = dist.log_prob(tA[mb])
                ratio = torch.exp(lp - tLP[mb])
                a_mb = tADV[mb]
                a_mb = (a_mb - a_mb.mean()) / (a_mb.std() + 1e-8)
                pg = -torch.min(ratio * a_mb, torch.clamp(ratio, 1 - cfg.clip, 1 + cfg.clip) * a_mb).mean()
                vl = ((v - tRET[mb]) ** 2).mean()
                loss = pg + cfg.vf * vl - cfg.ent * dist.entropy().mean()
                opt.zero_grad()
                loss.backward()
                nn.utils.clip_grad_norm_(net.parameters(), cfg.max_grad)
                opt.step()
        steps += B
        recent = ep_rets[-20:]
        h = {"steps": steps, "episodes": len(ep_rets), "mean_return_bps": float(np.mean(recent)) if recent else float("nan"),
             "wall_s": time.perf_counter() - t0}
        history.append(h)
        log(f"[rl] seed {seed} steps {steps} episodes {h['episodes']} mean return (last 20) {h['mean_return_bps']:.2f} bps "
            f"({h['wall_s']:.0f}s)")
    return net, history
