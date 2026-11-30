"""Engine, gateway, algos and TCA on a SYNTHETIC (agents-only) market."""

import numpy as np
import pytest

from mirage import _core as C
from mirage.algos import make_algo
from mirage.algos.base import TWAP, VWAP, AlmgrenChriss
from mirage.config import build_sim_config, deep_merge, load_profile
from mirage.engine import BUY, SELL, ExecSpec, mid_at, run_execution, sweep_limit
from mirage.tournament.tca import tca

SYN = {"synthetic_mid": 700000, "fundamental": {"sigma_ticks": 5.0},
       "agents": {"market_maker": {"count": 3, "gamma": 1e-4, "k": 2.0, "horizon_s": 1.0, "refresh_ms": 20,
                                   "quote_lots": 2000, "sigma_ticks": 5.0, "tox_sensitivity": 0.01},
                  "noise": {"count": 2, "market_rate": 2.0, "limit_rate": 3.0, "cancel_rate": 2.0},
                  "momentum": {"count": 1}}}


def prof():
    p = load_profile("small")
    p["sim"] = deep_merge(p["sim"], SYN)
    return p


def spec(algo_qty=20000, side=BUY, mode="synthetic", seed=1, horizon=300.0):
    return ExecSpec(date="2024-01-01", t_start=120 * 10**9, horizon_s=horizon, side=side, qty=algo_qty, rho=1.0,
                    seed=seed, decision_s=10.0, markout_s=(1.0, 10.0), mode=mode)


class Ctx:
    def __init__(self, sp):
        self.spec = sp
        self.prof = prof()
        self.arrival_mid2 = 1400000


def test_schedules_are_monotone_and_complete(monkeypatch, tmp_path):
    monkeypatch.setenv("MIRAGE_ARTIFACTS_DIR", str(tmp_path))
    sp = spec()
    for cls in (TWAP, VWAP, AlmgrenChriss):
        a = cls()
        a.reset(Ctx(sp))
        v = np.array([a.target(k, None) for k in range(a.n_steps + 1)])
        assert v[0] == pytest.approx(0.0, abs=1e-9) and v[-1] == pytest.approx(1.0)
        assert np.all(np.diff(v) >= -1e-12)
    ac = AlmgrenChriss({"risk_aversion": 1e-2})
    ac.reset(Ctx(sp))
    tw = TWAP({"jitter": 0.0})
    tw.reset(Ctx(sp))
    assert ac.target(5, None) > tw.target(5, None)  # risk-averse AC front-loads


def test_sweep_limit():
    assert sweep_limit(700000, BUY) == 700000 + 7000
    assert sweep_limit(700000, SELL) == 700000 - 7000


@pytest.mark.parametrize("name", ["twap", "vwap", "pov", "almgren_chriss"])
def test_execution_in_synthetic_market(name, monkeypatch, tmp_path):
    monkeypatch.setenv("MIRAGE_ARTIFACTS_DIR", str(tmp_path))
    r = run_execution(prof(), spec(), make_algo(name))
    assert r.arrival_mid2 > 0
    filled = int(r.fills["qty"].sum())
    assert 0 < filled <= 20000
    out = tca(r)
    comp = out["components_bps"]
    assert out["is_bps"] == pytest.approx(sum(comp.values()))
    assert out["cost_bps"] == pytest.approx(out["is_bps"] + out["completion_bps"])
    assert comp["impact"] == pytest.approx(0.0)  # no historical mid supplied -> m == h
    assert 0.0 <= out["passive_fill_ratio"] <= 1.0
    assert set(out["markouts_bps"]) == {"1", "10"}


def test_determinism_same_seed_same_hash(monkeypatch, tmp_path):
    monkeypatch.setenv("MIRAGE_ARTIFACTS_DIR", str(tmp_path))
    a = run_execution(prof(), spec(seed=3), make_algo("twap"), record=False)
    b = run_execution(prof(), spec(seed=3), make_algo("twap"), record=False)
    c = run_execution(prof(), spec(seed=4), make_algo("twap"), record=False)
    assert a.full_hash == b.full_hash and a.market_hash == b.market_hash
    assert a.full_hash != c.full_hash


def test_mid_at_asof():
    mids = {"ts": np.array([10, 20, 30]), "mid2": np.array([100, 102, 104])}
    assert mid_at(mids, np.array([5, 10, 25, 99])).tolist() == [100, 100, 102, 104]
    assert np.isnan(mid_at({"ts": np.zeros(0), "mid2": np.zeros(0)}, np.array([1]))).all()


def test_gateway_rejects_are_counted(monkeypatch, tmp_path):
    monkeypatch.setenv("MIRAGE_ARTIFACTS_DIR", str(tmp_path))
    p = prof()
    p["sim"] = deep_merge(p["sim"], {"risk": {"max_order_qty": 10}})
    r = run_execution(p, spec(algo_qty=5000), make_algo("twap"), record=False)
    assert sum(r.rejects.values()) > 0


def test_build_sim_config_maps_sections():
    p = prof()
    c = build_sim_config(p["sim"], p["instrument"], seed=9, rho=0.5, mode="synthetic")
    assert isinstance(c, C.SimConfig)
    assert c.seed == 9 and c.rho == 0.5 and c.mode == 1
    assert c.mm.count == 3 and c.fundamental_sigma_ticks == 5.0
    assert len(c.fees.tiers) == 3


def test_core_bindings_basics():
    assert C.blake3_hex(b"") == "af1349b9f5f9a1a6a0404dea36dcc9499bcb25c9adc112b7cc9a93cae41f3262"
    a = C.pcg64_draws(42, "x", 5)
    b = C.pcg64_draws(42, "x", 5)
    assert list(a) == list(b) and list(a) != list(C.pcg64_draws(42, "y", 5))
    assert C.build_info()["cxx_standard"] >= 202002
