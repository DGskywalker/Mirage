"""Run the C++ simulation over a historical window, optionally driving an execution algo.

This is the single code path used by fidelity, SMM calibration, the RL environment and
the tournament, so every number they report comes from the same simulator.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from mirage import _core as C
from mirage.config import build_sim_config, deep_merge
from mirage.data.load import Window, load_window
from mirage.util import artifacts_dir, read_json

BUY, SELL = 0, 1
LIMIT, MARKET, IOC, FOK, POST_ONLY = 0, 1, 2, 3, 4
S_INFLIGHT, S_WORKING, S_FILLED, S_CANCELLED, S_REJECTED = 0, 1, 2, 3, 4


def calibrated_sim_section(prof: dict[str, Any]) -> dict[str, Any]:
    """Profile `sim` section with calibrated parameters merged in (if calibration ran)."""
    sim = prof["sim"]
    p = artifacts_dir() / "calibration" / "sim_params.json"
    if p.exists():
        sim = deep_merge(sim, read_json(p)["sim"])
    return sim


def make_sim(prof: dict[str, Any], *, seed: int, rho: float, mode: str = "hybrid", window: Window | None = None,
             sim_override: dict[str, Any] | None = None, record: bool = True,
             calibrated: bool = True) -> C.Simulation:
    sim_sec = calibrated_sim_section(prof) if calibrated else prof["sim"]
    if sim_override:
        sim_sec = deep_merge(sim_sec, sim_override)
    if not record:
        sim_sec = deep_merge(sim_sec, {"record_mids": False, "record_prints": False})
    cfg = build_sim_config(sim_sec, prof["instrument"], seed=seed, rho=rho, mode=mode)
    s = C.Simulation(cfg)
    if window is not None and mode == "hybrid":
        window.load_into(s)
    return s


@dataclass
class MarketState:
    """What an algo is allowed to see at a decision time."""

    t: int
    bid: int | None
    ask: int | None
    bid_qty: int
    ask_qty: int
    filled: int
    remaining: int
    public_volume: int  # since execution start, excluding our fills
    elapsed_frac: float
    working: list[dict[str, Any]] = field(default_factory=list)

    @property
    def mid2(self) -> int | None:
        if self.bid is None or self.ask is None:
            return None
        return self.bid + self.ask


@dataclass
class ExecSpec:
    date: str
    t_start: int
    horizon_s: float
    side: int
    qty: int
    rho: float
    seed: int
    decision_s: float = 10.0
    markout_s: tuple[float, ...] = (1, 10, 60, 300)
    mode: str = "hybrid"
    sim_override: dict[str, Any] | None = None


@dataclass
class ExecResult:
    spec: ExecSpec
    fills: dict[str, np.ndarray]
    mids: dict[str, np.ndarray]
    prints: dict[str, np.ndarray]
    arrival_mid2: int
    end_mid2: int
    public_volume: int
    public_notional: float
    full_hash: str
    market_hash: str
    stats: dict[str, Any]
    wall_s: float
    orders_sent: int
    rejects: dict[str, int]
    tick: float = 0.1
    lot: float = 0.001


FINAL_SWEEP_BPS = 100.0  # limit of the forced completion order, beyond the opposite touch


def sweep_limit(opp_touch: int, side: int, bps: float = FINAL_SWEEP_BPS) -> int:
    """Limit price for a forced completion: ``bps`` through the opposite touch."""
    off = max(1, int(round(opp_touch * bps / 1e4)))
    return opp_touch + off if side == BUY else opp_touch - off


class Gateway:
    """Thin order-entry wrapper handed to algos."""

    def __init__(self, sim: C.Simulation, side: int):
        self.sim = sim
        self.side = side
        self.working: dict[int, dict[str, Any]] = {}
        self.sent = 0
        self.rejects: dict[str, int] = {}

    def limit(self, px: int, qty: int, post_only: bool = False) -> int:
        return self._send(POST_ONLY if post_only else LIMIT, px, qty)

    def ioc(self, px: int, qty: int) -> int:
        return self._send(IOC, px, qty)

    def market(self, qty: int) -> int:
        return self._send(MARKET, 0, qty)

    def _send(self, typ: int, px: int, qty: int) -> int:
        if qty <= 0:
            return 0
        oid = self.sim.submit(self.side, typ, int(px), int(qty))
        self.sent += 1
        o = self.sim.order(oid)
        if o and o["status"] == S_REJECTED:
            self.rejects[o["reason"]] = self.rejects.get(o["reason"], 0) + 1
            return 0
        if typ in (LIMIT, POST_ONLY):
            self.working[oid] = {"id": oid, "px": px, "qty": qty}
        return oid

    def cancel_all(self) -> None:
        for oid in list(self.working):
            self.sim.cancel(oid)

    def refresh(self) -> list[dict[str, Any]]:
        out = []
        for oid in list(self.working):
            o = self.sim.order(oid)
            if o is None or o["status"] in (S_FILLED, S_CANCELLED, S_REJECTED):
                if o is not None and o["status"] == S_REJECTED:
                    self.rejects[o["reason"]] = self.rejects.get(o["reason"], 0) + 1
                del self.working[oid]
            else:
                out.append(o)
        return out


def _concat_fills(chunks: list[dict[str, np.ndarray]]) -> dict[str, np.ndarray]:
    keys = ["ts", "id", "side", "px", "qty", "maker", "invisible", "fee"]
    if not chunks:
        return {k: np.zeros(0) for k in keys}
    return {k: np.concatenate([c[k] for c in chunks]) for k in keys}


class ExecutionSession:
    """Step-wise execution over one window. ``run_execution`` and the RL environment both
    drive this class, so every result comes from the same loop.

    Usage: ``begin()``; then for k in range(n_steps): ``state(k)`` -> act via ``gw`` ->
    next ``state(k+1)``; finally ``finish()``.
    """

    def __init__(self, prof: dict[str, Any], spec: ExecSpec, *, symbol: str | None = None, record: bool = True,
                 window: Window | None = None):
        self.wall0 = time.perf_counter()
        self.prof, self.spec, self.record = prof, spec, record
        symbol = symbol or prof["instrument"]["symbol"]
        tail = max(spec.markout_s) if spec.markout_s else 0.0
        self.t_end = spec.t_start + int(spec.horizon_s * 1e9)
        self.t_stop = self.t_end + int(tail * 1e9)
        if window is None and spec.mode == "hybrid":
            window = load_window(symbol, spec.date, spec.t_start, self.t_stop)
        self.sim = make_sim(prof, seed=spec.seed, rho=spec.rho, mode=spec.mode, window=window,
                            sim_override=spec.sim_override, record=record)
        self.t_first = int(window.ts[0]) if window is not None and len(window) else spec.t_start - 60 * 10**9
        self.n_steps = max(1, int(round(spec.horizon_s / spec.decision_s)))
        self.gw = Gateway(self.sim, spec.side)
        self.fills: list[dict[str, np.ndarray]] = []
        self.filled = 0
        self.done = False

    def begin(self) -> int:
        self.sim.start(self.t_first)
        self.sim.run_until(self.spec.t_start)
        bid, _, ask, _ = self.sim.strategy_l1()
        if bid is None or ask is None:
            bid, _, ask, _ = self.sim.market_l1()
        self.arrival = (bid + ask) if bid is not None and ask is not None else 0
        self.vol0 = self.sim.public_volume
        self.notional0 = self.sim.public_notional
        return self.arrival

    def _drain(self) -> None:
        f = self.sim.drain_fills()
        if f["qty"].size:
            self.fills.append(f)
            self.filled += int(f["qty"].sum())

    def state(self, k: int) -> MarketState:
        """Advance to decision step ``k`` and return what the algo may observe."""
        t = self.spec.t_start + int(k * self.spec.decision_s * 1e9)
        self.sim.run_until(t)
        self._drain()
        working = self.gw.refresh()
        b, bq, a, aq = self.sim.strategy_l1()
        return MarketState(t=t, bid=b, ask=a, bid_qty=bq, ask_qty=aq, filled=self.filled,
                           remaining=max(0, self.spec.qty - self.filled),
                           public_volume=self.sim.public_volume - self.vol0, elapsed_frac=k / self.n_steps,
                           working=working)

    def finish(self) -> ExecResult:
        sim, spec = self.sim, self.spec
        sim.run_until(self.t_end)
        self._drain()
        self.gw.cancel_all()
        sim.run_until(self.t_end)
        vol_h = sim.public_volume - self.vol0
        notional_h = sim.public_notional - self.notional0
        b, _, a, _ = sim.market_l1()
        end_mid = (b + a) if b is not None and a is not None else self.arrival
        sim.run_until(self.t_stop)
        f = sim.drain_fills()
        if f["qty"].size:
            self.fills.append(f)
        self.done = True
        return ExecResult(
            spec=spec, fills=_concat_fills(self.fills), mids=sim.mids() if self.record else {},
            prints=sim.prints() if self.record else {}, arrival_mid2=int(self.arrival), end_mid2=int(end_mid),
            public_volume=int(vol_h), public_notional=float(notional_h), full_hash=sim.full_hash(),
            market_hash=sim.market_hash(), stats=sim.stats(), wall_s=time.perf_counter() - self.wall0,
            orders_sent=self.gw.sent, rejects=self.gw.rejects, tick=float(self.prof["instrument"]["tick_size"]),
            lot=float(self.prof["instrument"]["lot_size"]),
        )


def run_execution(prof: dict[str, Any], spec: ExecSpec, algo: Any | None, *, symbol: str | None = None,
                  record: bool = True) -> ExecResult:
    """Simulate [t_start, t_start + horizon] (+ markout tail) with `algo` trading `spec.qty`.

    ``algo`` implements ``reset(ctx)`` and ``on_step(state, gw, k, n)``; ``None`` runs the
    market alone (used by fidelity and SMM).
    """
    ses = ExecutionSession(prof, spec, symbol=symbol, record=record)
    arrival = ses.begin()
    if algo is not None and spec.qty > 0:
        algo.reset(ExecContext(prof=prof, spec=spec, arrival_mid2=arrival))
        for k in range(ses.n_steps):
            st = ses.state(k)
            if st.remaining <= 0:
                ses.gw.cancel_all()
                continue
            algo.on_step(st, ses.gw, k, ses.n_steps)
    return ses.finish()


@dataclass
class ExecContext:
    prof: dict[str, Any]
    spec: ExecSpec
    arrival_mid2: int


def mid_at(mids: dict[str, np.ndarray], ts: np.ndarray) -> np.ndarray:
    """As-of lookup of mid2 (half ticks) at times ``ts`` from a recorded mid series."""
    if mids["ts"].size == 0:
        return np.full(np.shape(ts), np.nan)
    i = np.searchsorted(mids["ts"], ts, side="right") - 1
    i = np.clip(i, 0, mids["ts"].size - 1)
    return mids["mid2"][i].astype(np.float64)
