"""Gymnasium environment: liquidate/acquire a parent order inside the reactive simulator.

Episodes are drawn from the *training* days only. Each episode samples a day, a start
time, a side and a rho from the tournament grid, so the policy sees the reactive regimes it
will be evaluated in. Held-out days are never touched here (see ``mirage.rl.train``).

Action (discrete, per 10 s decision step): child size x price aggressiveness.
  0                 wait (cancel working orders)
  1 + 3*(m-1) + g   size m in {1, 2} TWAP slices (X/N), aggressiveness g in
                    {0: passive (one tick behind our touch), 1: at our touch, 2: cross (IOC)}
On the last step everything left is crossed, as for the schedule algos.

Observation: time left, remaining quantity, deviation from the TWAP schedule, spread, book
imbalance (signed for our side), return since arrival and over the last step (signed so that
positive is adverse), public volume vs expectation, working quantity, the queue position of
our working orders (quantity ahead / touch size), and rho.

Reward: minus the step's implementation-shortfall contribution in bps of the arrival
notional (fills vs arrival mid, plus fees). At the end, any residual the forced sweep could
not fill is charged its end-mid move plus the completion cost (``tca.completion_cost``), so
the episode return is minus the tournament's primary metric ``cost_bps``.
"""

from __future__ import annotations

from typing import Any

import gymnasium as gym
import numpy as np

from mirage.calibrate.common import NS
from mirage.data.l2approx import day_start_ns
from mirage.engine import BUY, SELL, ExecResult, ExecSpec, ExecutionSession, MarketState, sweep_limit
from mirage.tournament.tca import completion_cost

N_ACTIONS = 7
OBS_DIM = 11


def observe(st: MarketState, k: int, n: int, X: int, side: int, arrival2: int, prev_mid2: int | None,
            vol_rate_expected: float, rho: float) -> np.ndarray:
    """Normalised features; shared by the env and the deployed policy (no look-ahead)."""
    mid2 = st.mid2 if st.mid2 is not None else arrival2
    s = 1.0 if side == BUY else -1.0
    spread = (st.ask - st.bid) if (st.bid is not None and st.ask is not None) else 0
    tq = st.bid_qty + st.ask_qty
    imb = (st.bid_qty - st.ask_qty) / tq if tq > 0 else 0.0
    rem = st.remaining / X if X else 0.0
    sched_rem = 1.0 - k / n
    ret = s * (mid2 - arrival2) / max(arrival2, 1) * 1e4  # bps, signed so >0 is adverse
    ret_step = s * (mid2 - (prev_mid2 if prev_mid2 else mid2)) / max(arrival2, 1) * 1e4
    vr = st.public_volume / max(vol_rate_expected * max(k, 1), 1e-9) if k > 0 else 1.0
    working = sum(o["leaves"] for o in st.working) / X if X else 0.0
    own_q = st.bid_qty if side == BUY else st.ask_qty
    ahead = [o.get("ahead", 0) for o in st.working]
    qpos = min(min(ahead) / max(own_q, 1), 3.0) if ahead else 0.0
    f = np.array([1.0 - k / n, rem, rem - sched_rem, min(spread, 20) / 5.0, s * imb, np.clip(ret / 10.0, -5, 5),
                  np.clip(ret_step / 5.0, -5, 5), np.clip(np.log(max(vr, 1e-3)), -3, 3), min(working, 3.0), qpos, rho],
                 dtype=np.float32)
    return f


def apply_action(a: int, st: MarketState, gw: Any, X: int, n: int, side: int, slip_ticks: int = 3) -> None:
    if st.bid is None or st.ask is None:
        return
    own = st.bid if side == BUY else st.ask
    opp = st.ask if side == BUY else st.bid
    sg = 1 if side == BUY else -1
    slice_q = max(1, int(round(X / n)))
    if a == 0:
        gw.cancel_all()
        return
    m, g = 1 + (a - 1) // 3, (a - 1) % 3
    want = min(st.remaining, slice_q * m)
    if g == 2:
        gw.cancel_all()
        if want > 0:
            gw.ioc(opp + sg * slip_ticks, want)
        return
    px = own - sg if g == 0 else own
    resting = 0
    for o in st.working:
        if o["px"] != px:
            gw.sim.cancel(o["id"])
        else:
            resting += o["leaves"]
    if want > resting:
        gw.limit(px, want - resting)


def force_complete(st: MarketState, gw: Any, side: int) -> None:
    gw.cancel_all()
    if st.remaining > 0 and st.bid is not None and st.ask is not None:
        opp = st.ask if side == BUY else st.bid
        gw.ioc(sweep_limit(opp, side), st.remaining)


class ExecEnv(gym.Env):
    metadata = {"render_modes": []}

    def __init__(self, prof: dict[str, Any], days: list[str], adv_lots: float, seed: int = 0):
        super().__init__()
        self.prof = prof
        self.days = days
        rl = prof["rl"]
        self.horizon_s = float(rl["episode_minutes"]) * 60
        self.decision_s = float(rl["decision_s"])
        self.qty = max(1, int(round(adv_lots * float(rl["size_pct_adv"]) / 100.0)))
        self.rhos = [float(r) for r in prof["tournament"]["rhos"]]
        self.vol_rate = adv_lots / 86400.0 * self.decision_s  # expected public volume per step
        self.observation_space = gym.spaces.Box(-10, 10, shape=(OBS_DIM,), dtype=np.float32)
        self.action_space = gym.spaces.Discrete(N_ACTIONS)
        self._rng = np.random.default_rng(seed)
        self.result: ExecResult | None = None
        self.ses: ExecutionSession

    def _sample_spec(self) -> ExecSpec:
        r = self._rng
        d = self.days[int(r.integers(len(self.days)))]
        latest = 86400 - self.horizon_s - 600
        t0 = day_start_ns(d) + int(r.uniform(300, latest)) * NS
        return ExecSpec(date=d, t_start=t0, horizon_s=self.horizon_s, side=int(r.integers(2)), qty=self.qty,
                        rho=self.rhos[int(r.integers(len(self.rhos)))], seed=int(r.integers(1 << 30)),
                        decision_s=self.decision_s, markout_s=())

    def reset(self, *, seed: int | None = None, options: dict[str, Any] | None = None):
        if seed is not None:
            self._rng = np.random.default_rng(seed)
        fixed = options["spec"] if options and "spec" in options else None
        for _ in range(20):  # resample start times that have no valid quote
            spec = fixed or self._sample_spec()
            self.xspec = spec
            self.ses = ExecutionSession(self.prof, spec, record=False)
            self.arrival = self.ses.begin()
            if self.arrival > 0 or fixed is not None:
                break
        if self.arrival <= 0:
            raise RuntimeError(f"no valid quote at episode start {self.xspec}")
        self.k = 0
        self.prev_mid2: int | None = None
        self.cost_seen = 0.0
        self.st = self.ses.state(0)
        return self._obs(), {}

    def _obs(self) -> np.ndarray:
        return observe(self.st, self.k, self.ses.n_steps, self.xspec.qty, self.xspec.side, self.arrival, self.prev_mid2,
                       self.vol_rate, self.xspec.rho)

    def _cost_bps(self) -> float:
        """Cumulative IS of fills so far (bps of arrival notional), incl. fees."""
        fills = self.ses.fills
        if not fills:
            return 0.0
        s = 1.0 if self.xspec.side == BUY else -1.0
        m0 = self.arrival / 2.0
        tot = 0.0
        tick, lot = float(self.prof["instrument"]["tick_size"]), float(self.prof["instrument"]["lot_size"])
        for f in fills:
            q = f["qty"].astype(np.float64)
            tot += s * float((q * (f["px"] - m0)).sum()) + float(f["fee"].sum()) / (tick * lot)
        return tot / (self.xspec.qty * m0) * 1e4

    def step(self, action: int):
        ses, n = self.ses, self.ses.n_steps
        if self.st.remaining <= 0:
            ses.gw.cancel_all()
        else:
            if self.k == n - 1:
                force_complete(self.st, ses.gw, self.xspec.side)
            else:
                apply_action(int(action), self.st, ses.gw, self.xspec.qty, n, self.xspec.side)
        self.prev_mid2 = self.st.mid2
        self.k += 1
        terminated = self.k >= n
        if terminated:
            res = ses.finish()
            self.result = res
            unfilled = max(0, self.xspec.qty - int(res.fills["qty"].sum()))
            cost = self._cost_bps()
            if unfilled > 0:  # the final sweep ran out of book: opportunity + completion cost
                s = 1.0 if self.xspec.side == BUY else -1.0
                den = self.xspec.qty * self.arrival / 2.0
                cost += s * unfilled * (res.end_mid2 / 2.0 - self.arrival / 2.0) / den * 1e4
                cost += completion_cost(unfilled, res.tick, res.lot) / den * 1e4
        else:
            self.st = ses.state(self.k)
            cost = self._cost_bps()
        r = -(cost - self.cost_seen)
        self.cost_seen = cost
        obs = self._obs() if not terminated else np.zeros(OBS_DIM, dtype=np.float32)
        return obs, float(r), terminated, False, {}


__all__ = ["ExecEnv", "observe", "apply_action", "force_complete", "N_ACTIONS", "OBS_DIM", "SELL"]
