"""Benchmarks: the C++ Google Benchmark suite (synthetic inputs, labelled SYNTHETIC) plus
real-data replay throughput through the Python bindings. Results go to
``artifacts/bench/bench.json`` with the machine specification."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

from mirage import _core as C
from mirage.util import REPO_ROOT, artifacts_dir, git_sha, machine_info, write_json


def _bench_binary() -> Path | None:
    env = os.environ.get("MIRAGE_BENCH_BIN")
    cands = [Path(env)] if env else []
    cands += [REPO_ROOT / "build" / "release" / "mirage_bench"]
    for c in cands:
        if c.exists():
            return c
    return None


def cpp_bench(min_time: str = "0.5s") -> dict[str, Any]:
    b = _bench_binary()
    if b is None:
        return {"error": "mirage_bench not built (cmake --preset release && cmake --build build/release)"}
    out = subprocess.run([str(b), "--benchmark_format=json", f"--benchmark_min_time={min_time}"], capture_output=True,
                         text=True, check=True)
    raw = json.loads(out.stdout)
    rows = []
    for r in raw["benchmarks"]:
        skip = {"family_index", "per_family_instance_index", "run_name", "run_type", "repetitions",
                "repetition_index", "threads", "aggregate_name", "aggregate_unit"}
        rows.append({k: v for k, v in r.items() if k not in skip})
    return {"label": "SYNTHETIC inputs (generated order flow)", "context": raw.get("context", {}), "benchmarks": rows}


def replay_bench(prof: dict[str, Any] | None = None) -> dict[str, Any]:
    """Real-data replay throughput (one hour of the first held-out day, rho 0 and 1)."""
    from mirage.calibrate.common import NS, test_days
    from mirage.config import load_profile
    from mirage.data.l2approx import day_start_ns
    from mirage.engine import BUY, ExecSpec, run_execution

    prof = prof or load_profile("small")
    d = test_days(prof)[0]
    t0 = day_start_ns(d) + 14 * 3600 * NS
    out: dict[str, Any] = {}
    for rho in (0.0, 1.0):
        best = None
        for rep in range(3):
            r = run_execution(prof, ExecSpec(date=d, t_start=t0, horizon_s=3600, side=BUY, qty=0, rho=rho, seed=rep,
                                             markout_s=()), None, record=False)
            ev = int(r.stats["events_processed"])
            rate = ev / r.wall_s
            if best is None or rate > best["events_per_s"]:
                best = {"events": ev, "wall_s": r.wall_s, "events_per_s": rate}
        out[f"rho_{rho}"] = best
    out["note"] = "real data; wall time includes window loading and Python-side setup"
    out["date"] = d
    return out


def run_bench(prof: dict[str, Any] | None = None) -> dict[str, Any]:
    res = {"machine": machine_info(), "build": C.build_info(), "git_sha": git_sha(), "cpp": cpp_bench(),
           "replay_real_data": replay_bench(prof)}
    write_json(artifacts_dir() / "bench" / "bench.json", res)
    return res
