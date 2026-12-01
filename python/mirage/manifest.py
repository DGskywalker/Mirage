"""Run manifests (seed, config hash, data hash, binary git SHA, compiler, event-log hashes)
and `mirage replay`: re-run a recorded run and check its event-log hashes bit for bit."""

from __future__ import annotations

from dataclasses import asdict
from functools import lru_cache
from pathlib import Path
from typing import Any

from mirage import _core as C
from mirage.engine import ExecSpec, calibrated_sim_section, run_execution
from mirage.util import artifacts_dir, git_sha, hash_files, hash_obj, read_json, write_json


@lru_cache(maxsize=1)
def code_hash() -> str:
    """BLAKE3 of the Python sources that can affect a run's result, plus the compiled core,
    so a cache key changes with uncommitted code changes too (the git SHA alone does not).
    Presentation-only modules (dashboard export, figures, README, CLI, bench) are excluded."""
    pkg = Path(__file__).parent
    skip = {"export", "figures", "report"}
    files = sorted(f for f in pkg.rglob("*.py")
                   if not (set(f.relative_to(pkg).parts) & skip) and f.name not in ("cli.py", "bench.py"))
    files.append(Path(C.__file__))
    return hash_files(files)


def calibration_hash() -> str:
    d = artifacts_dir() / "calibration"
    files = [d / "sim_params.json", d / "calibration.json"]
    return hash_files([f for f in files if f.exists()]) if any(f.exists() for f in files) else "none"


def policy_hash() -> str:
    d = artifacts_dir() / "rl"
    files = sorted(d.glob("policy_seed*.pt")) if d.exists() else []
    if (d / "summary.json").exists():
        files.append(d / "summary.json")
    return hash_files(files) if files else "none"


def build_manifest(prof: dict[str, Any], spec: ExecSpec, algo: str, algo_params: dict[str, Any] | None,
                   data_hash: str) -> dict[str, Any]:
    sim = calibrated_sim_section(prof)
    info = C.build_info()
    return {
        "profile": prof.get("profile"), "algo": algo, "algo_params": algo_params or {},
        "spec": {k: (list(v) if isinstance(v, tuple) else v) for k, v in asdict(spec).items()},
        "seed": spec.seed, "config_hash": hash_obj({"sim": sim, "instrument": prof["instrument"]}),
        "calibration_hash": calibration_hash(), "policy_hash": policy_hash() if algo == "rl" else None,
        "data_hash": data_hash, "git_sha": git_sha(), "code_hash": code_hash(), "compiler": info["compiler"], "build_type": info["build_type"],
    }


def run_key(manifest: dict[str, Any]) -> str:
    """Content address of a run: everything that determines its output (the git SHA too,
    so a code change never serves stale results)."""
    return hash_obj(manifest)


def write_manifest(manifest: dict[str, Any], hashes: dict[str, str]) -> Path:
    key = run_key(manifest)
    p = artifacts_dir() / "manifests" / f"{key}.json"
    write_json(p, {**manifest, "run_id": key, **hashes})
    return p


def verify_sample(n: int = 10, seed: int = 0) -> dict[str, Any]:
    """Replay ``n`` sampled tournament runs and record whether their hashes match."""
    import numpy as np

    d = artifacts_dir() / "manifests"
    # only runs produced by the current code: older manifests describe superseded code and
    # are expected to differ (their warnings say so when replayed individually)
    ch = code_hash()
    ids = sorted(p.stem for p in d.glob("*.json") if read_json(p).get("code_hash") == ch)
    rng = np.random.default_rng(seed)
    pick = [ids[i] for i in sorted(rng.choice(len(ids), size=min(n, len(ids)), replace=False))] if ids else []
    rows = [replay(i) for i in pick]
    out = {"checked": len(rows), "matched": sum(r["match"] for r in rows), "runs": rows,
           "status": "ok" if rows and all(r["match"] for r in rows) else ("none" if not rows else "mismatch")}
    write_json(artifacts_dir() / "determinism.json", out)
    return out


def replay(run_id: str, prof: dict[str, Any] | None = None) -> dict[str, Any]:
    """Re-run the run described by ``artifacts/manifests/<run_id>.json``; compare hashes."""
    from mirage.algos import make_algo
    from mirage.config import load_profile

    p = artifacts_dir() / "manifests" / f"{run_id}.json"
    if not p.exists():
        matches = sorted((artifacts_dir() / "manifests").glob(f"{run_id}*.json"))
        if len(matches) != 1:
            raise FileNotFoundError(f"no unique manifest for {run_id!r}")
        p = matches[0]
    m = read_json(p)
    prof = prof or load_profile(m["profile"])
    sp = dict(m["spec"])
    sp["markout_s"] = tuple(sp["markout_s"])
    spec = ExecSpec(**sp)
    warnings = []
    cur = build_manifest(prof, spec, m["algo"], m.get("algo_params"), m["data_hash"])
    for k in ("config_hash", "calibration_hash", "git_sha", "code_hash", "compiler", "policy_hash"):
        if cur.get(k) != m.get(k):
            warnings.append(f"{k} differs: recorded {m.get(k)} now {cur.get(k)}")
    algo = make_algo(m["algo"], m.get("algo_params")) if m["algo"] != "none" else None
    res = run_execution(prof, spec, algo, record=False)
    ok = res.full_hash == m["full_hash"] and res.market_hash == m["market_hash"]
    return {"run_id": m["run_id"], "match": ok, "recorded": {"full_hash": m["full_hash"], "market_hash": m["market_hash"]},
            "replayed": {"full_hash": res.full_hash, "market_hash": res.market_hash}, "warnings": warnings}
