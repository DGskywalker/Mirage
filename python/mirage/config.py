"""Profiles and experiment configuration (YAML) plus the SimConfig builder."""

from __future__ import annotations

import copy
import datetime as dt
from pathlib import Path
from typing import Any

import yaml

from mirage.util import REPO_ROOT, hash_obj

PROFILES_DIR = REPO_ROOT / "configs" / "profiles"


def deep_merge(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def load_yaml(path: Path | str) -> dict[str, Any]:
    with open(path) as f:
        return yaml.safe_load(f) or {}


def load_profile(name: str = "small") -> dict[str, Any]:
    base = load_yaml(PROFILES_DIR / "base.yaml")
    p = PROFILES_DIR / f"{name}.yaml"
    if not p.exists():
        raise FileNotFoundError(f"unknown profile {name!r} ({p})")
    prof = deep_merge(base, load_yaml(p))
    prof["profile"] = name
    return prof


def date_range(start: str, end: str) -> list[str]:
    a = dt.date.fromisoformat(start)
    b = dt.date.fromisoformat(end)
    out = []
    while a <= b:
        out.append(a.isoformat())
        a += dt.timedelta(days=1)
    return out


def profile_days(prof: dict[str, Any]) -> list[str]:
    return date_range(prof["data"]["start"], prof["data"]["end"])


def config_hash(cfg: dict[str, Any]) -> str:
    return hash_obj(cfg)


def build_sim_config(sim: dict[str, Any], instrument: dict[str, Any], *, seed: int, rho: float, mode: str = "hybrid"):
    """Translate a YAML ``sim`` section into the C++ ``SimConfig``."""
    from mirage import _core as C

    c = C.SimConfig()
    c.seed = int(seed)
    c.rho = float(rho)
    c.mode = 1 if mode == "synthetic" else 0
    c.inst.tick_size = float(instrument["tick_size"])
    c.inst.lot_size = float(instrument["lot_size"])
    stp = sim.get("stp", "cancel_taker")
    c.stp = {"none": C.Stp.None_, "cancel_taker": C.Stp.CancelTaker, "cancel_maker": C.Stp.CancelMaker}[stp]
    lat = sim.get("latency", {})
    c.latency.model = {"static": 0, "lognormal": 1}[lat.get("model", "lognormal")]
    for k in ("submit_us", "cancel_us", "md_us", "sigma"):
        if k in lat:
            setattr(c.latency, k, float(lat[k]))
    fees = sim.get("fees", {})
    tiers = fees.get("tiers", [{"min_volume": 0, "maker_bps": 2.0, "taker_bps": 5.0}])
    c.fees.tiers = [C.FeeTier(float(t["min_volume"]), float(t["maker_bps"]), float(t["taker_bps"])) for t in tiers]
    c.fees.volume_30d = float(fees.get("volume_30d", 0.0))
    imp = sim.get("impact", {})
    for k, v in imp.items():
        setattr(c.impact, k, bool(v) if k == "enabled" else float(v))
    q = sim.get("queue", {})
    c.queue.model = {"pro_rata": 0, "front_biased": 1, "back_biased": 2}[q.get("model", "pro_rata")]
    c.queue.bias = float(q.get("bias", 0.5))
    for k, v in sim.get("react", {}).items():
        setattr(c.react, k, int(v) if k == "reroute_ticks" else float(v))
    for k, v in sim.get("risk", {}).items():
        if k in ("max_order_qty", "max_position", "max_msgs"):
            setattr(c.risk, k, int(v))
        elif k == "kill_switch":
            c.risk.kill_switch = bool(v)
        else:
            setattr(c.risk, k, float(v))
    agents = sim.get("agents", {})
    for section, obj in (("market_maker", c.mm), ("momentum", c.mom), ("noise", c.noise)):
        for k, v in agents.get(section, {}).items():
            cur = getattr(obj, k)
            setattr(obj, k, type(cur)(v))
    c.record_mids = bool(sim.get("record_mids", True))
    c.record_prints = bool(sim.get("record_prints", True))
    if "synthetic_mid" in sim:
        c.synthetic_mid = int(sim["synthetic_mid"])
    for k, v in sim.get("fundamental", {}).items():
        setattr(c, f"fundamental_{k}", float(v))
    return c
