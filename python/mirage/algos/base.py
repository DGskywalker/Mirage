"""Common execution-algo interface and the schedule-following executor.

Every algo exposes a *target cumulative fraction* ``target(k)`` of the parent order to be
complete by decision step ``k``. The shared executor turns that schedule into child orders:

* the next slice is posted passively at our own touch (joining the queue),
* if we fall behind the schedule by more than ``catchup`` slices, the deficit is crossed
  with a marketable IOC limited ``catchup_bps`` (at least ``slip_ticks``) through the
  opposite touch, so large schedules keep up instead of piling residual into the end,
* on the final step everything left is swept up to 100 bps through the opposite touch
  (``force_complete``), except for POV, whose
  residual is left unexecuted and charged as opportunity cost.
"""

from __future__ import annotations

import math
import zlib
from typing import Any

import numpy as np

from mirage.engine import BUY, ExecContext, Gateway, MarketState, sweep_limit
from mirage.util import artifacts_dir, read_json


class ExecAlgo:
    name = "base"
    force_complete = True

    def __init__(self, params: dict[str, Any] | None = None):
        self.params = params or {}
        self.slip_ticks = int(self.params.get("slip_ticks", 3))
        self.catchup = float(self.params.get("catchup", 1.0))
        self.catchup_bps = float(self.params.get("catchup_bps", 5.0))

    # ---- interface used by mirage.engine.run_execution
    def reset(self, ctx: ExecContext) -> None:
        self.ctx = ctx
        self.X = ctx.spec.qty
        self.side = ctx.spec.side
        self.n_steps = max(1, int(round(ctx.spec.horizon_s / ctx.spec.decision_s)))
        self.rng = np.random.default_rng(ctx.spec.seed * 7919 + zlib.crc32(self.name.encode()) % 1000)
        self.prepare()

    def prepare(self) -> None:  # pragma: no cover - overridden
        pass

    def target(self, k: int, st: MarketState) -> float:
        raise NotImplementedError

    def on_step(self, st: MarketState, gw: Gateway, k: int, n: int) -> None:
        if st.bid is None or st.ask is None:
            return
        own_touch = st.bid if self.side == BUY else st.ask
        opp_touch = st.ask if self.side == BUY else st.bid
        sgn = 1 if self.side == BUY else -1
        if k == n - 1 and self.force_complete:
            gw.cancel_all()
            if st.remaining > 0:
                gw.ioc(sweep_limit(opp_touch, self.side), st.remaining)
            return
        sched_now = min(self.X, self.target(k, st) * self.X)
        sched_next = min(self.X, self.target(k + 1, st) * self.X)
        slice_q = max(1.0, self.X / self.n_steps)
        deficit = sched_now - st.filled
        crossed = 0
        if deficit > self.catchup * slice_q:
            crossed = int(min(deficit, st.remaining))
            depth = max(self.slip_ticks, int(round(opp_touch * self.catchup_bps / 1e4)))
            gw.ioc(opp_touch + sgn * depth, crossed)
        want_post = int(max(0.0, sched_next - max(st.filled + crossed, sched_now)))
        want_post = min(want_post, max(0, st.remaining - crossed))
        resting = 0
        for o in st.working:
            if o["px"] != own_touch:
                gw.sim.cancel(o["id"])
            else:
                resting += o["leaves"]
        if want_post > resting:
            gw.limit(own_touch, want_post - resting)


class TWAP(ExecAlgo):
    """Equal time slices with randomised slice boundaries (child timing jitter)."""

    name = "twap"

    def prepare(self) -> None:
        n = self.n_steps
        jitter = float(self.params.get("jitter", 0.3))
        b = np.arange(n + 1, dtype=float)
        b[1:-1] += self.rng.uniform(-jitter, jitter, size=n - 1)
        self.bounds = np.maximum.accumulate(np.clip(b / n, 0, 1))

    def target(self, k: int, st: MarketState) -> float:
        return float(self.bounds[min(k, self.n_steps)])


class VWAP(ExecAlgo):
    """Follows the intraday volume curve estimated on the training days."""

    name = "vwap"

    def prepare(self) -> None:
        curve = volume_curve()
        sp = self.ctx.spec
        day0 = sp.t_start - (sp.t_start % (86400 * 10**9))
        m0 = int((sp.t_start - day0) // (60 * 10**9))
        minutes = max(1, int(math.ceil(sp.horizon_s / 60)))
        w = np.array([curve[(m0 + i) % 1440] for i in range(minutes)], dtype=float)
        w = np.where(w > 0, w, 1e-9)
        cum = np.concatenate([[0.0], np.cumsum(w) / w.sum()])
        step_t = np.arange(self.n_steps + 1) * sp.decision_s / 60.0
        self.cum = np.interp(step_t, np.arange(minutes + 1), cum)

    def target(self, k: int, st: MarketState) -> float:
        return float(self.cum[min(k, self.n_steps)])


class POV(ExecAlgo):
    """Participates at a target share of observed market volume; does not force completion."""

    name = "pov"
    force_complete = False

    def prepare(self) -> None:
        self.rate = float(self.params.get("rate", 0.15))

    def target(self, k: int, st: MarketState) -> float:
        if self.X <= 0:
            return 1.0
        if k <= 0 or st.elapsed_frac <= 0:
            return 0.0
        v_rate = st.public_volume / max(st.elapsed_frac, 1e-9) / self.n_steps  # per step
        projected = st.public_volume + (k - st.elapsed_frac * self.n_steps) * v_rate
        mine = self.rate / (1.0 - self.rate) * max(projected, 0.0)
        return min(1.0, mine / self.X)


class AlmgrenChriss(ExecAlgo):
    """Closed-form AC trajectory x(t) = X sinh(kappa (T - t)) / sinh(kappa T)."""

    name = "almgren_chriss"

    def prepare(self) -> None:
        ac = calibration_value("ac", {})
        sp = self.ctx.spec
        lam = float(self.params.get("risk_aversion", 1e-6))  # 1/USD
        sigma = float(ac.get("sigma_usd_per_sqrt_s", 7.0))
        b = float(ac.get("temp_impact_usd_per_btc_per_btc", 0.5))
        eta = b * sp.decision_s  # USD per BTC per (BTC/s)
        self.kappa = math.sqrt(max(lam * sigma**2 / max(eta, 1e-12), 1e-18))
        T = sp.horizon_s
        kt = self.kappa * T
        t = np.arange(self.n_steps + 1) * sp.decision_s
        if kt < 1e-6:
            self.cum = t / T
        else:
            # numerically stable 1 - sinh(k(T-t))/sinh(kT)
            self.cum = 1.0 - np.exp(-self.kappa * t) * (1 - np.exp(-2 * self.kappa * (T - t))) / (1 - np.exp(-2 * kt))
        self.kappa_T = kt

    def target(self, k: int, st: MarketState) -> float:
        return float(self.cum[min(k, self.n_steps)])


def calibration_value(key: str, default: Any) -> Any:
    p = artifacts_dir() / "calibration" / "calibration.json"
    if not p.exists():
        return default
    return read_json(p).get(key, default)


def volume_curve() -> list[float]:
    vc = calibration_value("volume_curve", None)
    if vc is None:
        return [1.0 / 1440] * 1440
    return list(vc["minute_share"])


ALGOS: dict[str, type[ExecAlgo]] = {"twap": TWAP, "vwap": VWAP, "pov": POV, "almgren_chriss": AlmgrenChriss}


def make_algo(name: str, params: dict[str, Any] | None = None) -> Any:
    if name == "rl":
        from mirage.rl.policy_algo import RLAlgo

        return RLAlgo(params)
    return ALGOS[name](params)
