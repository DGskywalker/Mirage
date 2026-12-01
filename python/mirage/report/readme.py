"""Render README.md from the Jinja2 template and the latest artifacts. Never edit the
numbers in README.md by hand: change the template and re-render."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import jinja2
import numpy as np

from mirage.util import REPO_ROOT, artifacts_dir, read_json

TEMPLATES = Path(__file__).parent / "templates"
ALGO_LABEL = {"twap": "TWAP", "vwap": "VWAP", "pov": "POV", "almgren_chriss": "Almgren–Chriss", "rl": "RL (PPO)"}


def _ld(p: Path) -> Any:
    return read_json(p) if p.exists() else None


def _lighthouse(A: Path) -> dict[str, Any] | None:
    lh = _ld(A / "lighthouse.json")
    if not lh or not lh.get("pages"):
        return None
    cats = next(iter(lh["pages"].values())).keys()
    lh["mins"] = {c: min(p[c] for p in lh["pages"].values()) for c in cats}
    return lh


def fmt(x: Any, nd: int = 2, sign: bool = False) -> str:
    if x is None:
        return "–"
    try:
        v = float(x)
    except (TypeError, ValueError):
        return str(x)
    if not np.isfinite(v):
        return "–"
    return f"{v:+.{nd}f}" if sign else f"{v:.{nd}f}"


def context(prof: dict[str, Any] | None = None) -> dict[str, Any]:
    A = artifacts_dir()
    ctx: dict[str, Any] = {
        "cal": _ld(A / "calibration" / "calibration.json"), "fid": _ld(A / "fidelity" / "report_card.json"),
        "tour": _ld(A / "tournament" / "summary.json"), "rl": _ld(A / "rl" / "summary.json"),
        "bench": _ld(A / "bench" / "bench.json"), "dq": _ld(A / "data_quality.json"),
        "det": _ld(A / "determinism.json"), "hawkes": _ld(A / "calibration" / "hawkes.json"),
        "cov": _ld(A / "coverage.json"), "fuzz": _ld(A / "fuzz" / "summary.json"),
        "lighthouse": _lighthouse(A),
        "dashboard_url": os.environ.get("MIRAGE_DASHBOARD_URL") or "https://<your-vercel-project>.vercel.app",
        "repo": os.environ.get("MIRAGE_REPO_SLUG") or "<owner>/mirage", "algo_label": ALGO_LABEL,
        "profile": (prof or {}).get("profile", "small"),
    }
    t = ctx["tour"]
    if t:
        r_hi = max(t["rhos"])
        ctx["rho_hi"] = r_hi
        ctx["gap_mean"] = float(np.mean([g["gap_bps"] for g in t["mirage_gap"]]))
        ctx["gap_sorted"] = sorted(t["mirage_gap"], key=lambda g: -g["gap_bps"])
        rows = []
        for a in t["algos"]:
            def cell(rho: float, key: str, a: str = a) -> Any:
                return next((r[key] for r in t["table"] if r["algo"] == a and r["rho"] == rho), None)
            g = next(x for x in t["mirage_gap"] if x["algo"] == a)
            rows.append({"algo": ALGO_LABEL.get(a, a), "c0": cell(min(t["rhos"]), "cost_mean"),
                         "c1": cell(r_hi, "cost_mean"), "lo1": cell(r_hi, "cost_lo"), "hi1": cell(r_hi, "cost_hi"),
                         "is1": cell(r_hi, "is_mean"), "comp1": cell(r_hi, "completion_bps"),
                         "gap": g["gap_bps"], "gap_lo": g["lo"], "gap_hi": g["hi"], "risk": cell(r_hi, "risk_std_bps"),
                         "fill": cell(r_hi, "fill_rate"), "passive": cell(r_hi, "passive_fill_ratio")})
        ctx["results"] = sorted(rows, key=lambda r: r["c1"])
        ctx["ranking_hi"] = t["ranking"][str(r_hi)]
    b = ctx["bench"]
    if b:
        ctx["bench_rows"] = b["cpp"]["benchmarks"]
    return ctx


def render(prof: dict[str, Any] | None = None, out: Path | None = None) -> Path:
    env = jinja2.Environment(loader=jinja2.FileSystemLoader([TEMPLATES, REPO_ROOT / "docs"]), undefined=jinja2.StrictUndefined,
                             keep_trailing_newline=True, trim_blocks=True, lstrip_blocks=True)
    env.filters["f"] = fmt
    env.filters["label"] = lambda a: ALGO_LABEL.get(a, a)
    out = out or REPO_ROOT / "README.md"
    out.write_text(env.get_template("README.md.j2").render(**context(prof)))
    return out
