"""End-to-end pipeline on a SYNTHETIC market: normalise -> calibrate -> fidelity -> RL ->
tournament -> determinism replay -> exports, figures, README. Exercises the real code paths
with tiny budgets."""

import json

import numpy as np
import polars as pl
import pytest
from typer.testing import CliRunner

from mirage.util import artifacts_dir, read_json


def test_normalise_quarantines_bad_rows(market):
    q = market["quality"]["2024-01-01"]
    assert q["bookTicker"]["quarantined"].get("CROSSED_BOOK", 0) == 2
    assert q["bookTicker"]["quarantined"].get("NONPOSITIVE_SIZE", 0) == 1
    assert q["coverage"]["events"] > 100000
    assert q["l2"]["bookDepth_available"]


def test_data_check_summary(market):
    from mirage.data.pipeline import check

    s = check(market["prof"])
    assert (artifacts_dir() / "data_quality.json").exists()
    assert json.dumps(s)


def test_load_window_starts_with_snapshot_and_touch(market):
    from mirage.data.l2approx import day_start_ns
    from mirage.data.load import load_window

    t0 = day_start_ns("2024-01-02") + 3600 * 10**9
    w = load_window("BTCUSDT", "2024-01-02", t0, t0 + 60 * 10**9)
    assert w.kind[0] == 2 and set(w.kind[:3].tolist()) >= {0, 2}
    assert np.all(np.diff(w.ts) >= 0)


def test_calibration_outputs(calibrated):
    c = calibrated["cal"]
    d = artifacts_dir() / "calibration"
    for f in ("calibration.json", "hawkes.json", "propagator.json", "smm.json", "sim_params.json", "synthetic_params.json"):
        assert (d / f).exists(), f
    assert c["train_days"] == ["2024-01-01", "2024-01-02"]
    assert c["adv"]["lots"] > 0
    assert len(c["volume_curve"]["minute_share"]) == 1440
    assert sum(c["volume_curve"]["minute_share"]) == pytest.approx(1.0)
    sp = read_json(d / "sim_params.json")["sim"]
    assert sp["agents"]["noise"]["market_rate"] > 0
    assert "g0_ticks" in sp["impact"]


@pytest.fixture(scope="session")
def fidelity(calibrated):
    from mirage.fidelity.suite import run_fidelity

    return run_fidelity(calibrated["prof"], log=lambda *_: None)


def test_fidelity_card(fidelity):
    card = fidelity["card"]
    assert set(card) == {"fat_tails", "vol_clustering", "no_linear_acf", "sign_long_memory", "sqrt_impact", "spread",
                         "depth", "seasonality"}
    for v in card.values():
        assert v["status"] in ("pass", "warn", "fail", "not_evaluated")
    assert isinstance(fidelity["certified"], bool)
    assert (artifacts_dir() / "fidelity" / "report_card.json").exists()


def test_gate_force_stamps_uncertified(fidelity, tmp_path, monkeypatch):
    from mirage.fidelity.suite import require_certified

    rc = read_json(artifacts_dir() / "fidelity" / "report_card.json")
    if rc["certified"]:
        assert require_certified(False)["stamp"] == "CERTIFIED"
    else:
        with pytest.raises(RuntimeError):
            require_certified(False)
        assert require_certified(True)["stamp"] == "UNCERTIFIED"
    monkeypatch.setenv("MIRAGE_ARTIFACTS_DIR", str(tmp_path))
    with pytest.raises(RuntimeError):
        require_certified(False)
    assert require_certified(True)["stamp"] == "UNCERTIFIED"


@pytest.fixture(scope="session")
def rl(calibrated):
    from mirage.rl.train import run_training

    return run_training(calibrated["prof"], log=lambda *_: None)


def test_rl_training_and_policy(rl):
    assert rl["selected_seed"] == 5
    assert (artifacts_dir() / "rl" / "policy_seed5.pt").exists()
    assert np.isfinite(rl["rl_minus_twap_test_bps"]["mean"])
    assert rl["n_test_episodes"] == 4


def test_rl_env_contract(calibrated):
    from mirage.calibrate.common import train_days
    from mirage.rl.env import N_ACTIONS, OBS_DIM, ExecEnv

    prof = calibrated["prof"]
    env = ExecEnv(prof, train_days(prof), calibrated["cal"]["adv"]["lots"], seed=1)
    obs, _ = env.reset(seed=1)
    assert obs.shape == (OBS_DIM,)
    total, done = 0.0, False
    a = 0
    while not done:
        obs, r, done, _, _ = env.step(a % N_ACTIONS)
        total += r
        a += 1
    assert env.result is not None
    assert np.isfinite(total)


@pytest.fixture(scope="session")
def tournament(fidelity, rl):
    from mirage.tournament.grid import run_tournament

    prof = fidelity and rl and __import__("tests.conftest", fromlist=["test_profile"]).test_profile()
    return run_tournament(prof, force=True, n_workers=2, log=lambda *_: None)


def test_tournament_summary(tournament):
    t = tournament
    assert t["n_runs"] == 1 * 2 * 1 * 2 * 2 * 5  # sizes x sides x starts x rhos x seeds x algos
    assert {g["algo"] for g in t["mirage_gap"]} == {"twap", "vwap", "pov", "almgren_chriss", "rl"}
    runs = pl.read_parquet(artifacts_dir() / "tournament" / "runs.parquet")
    comp = runs.select(pl.sum_horizontal("spread_bps", "impact_bps", "timing_bps", "opportunity_bps", "fees_bps"))
    assert np.allclose(comp.to_series().to_numpy(), runs["is_bps"].to_numpy())
    assert np.allclose(runs["cost_bps"].to_numpy(), (runs["is_bps"] + runs["completion_bps"]).to_numpy())
    assert (runs["completion_bps"].to_numpy() >= 0).all()
    # rho = 0: the simulated mid tracks history (up to one-event lags after trade-throughs)
    assert np.abs(runs.filter(pl.col("rho") == 0.0)["impact_bps"].to_numpy()).max() < 0.05
    assert t["stamp"] in ("CERTIFIED", "UNCERTIFIED")


def test_tournament_cache_hits(tournament):
    from mirage.tournament.grid import run_tournament
    from tests.conftest import test_profile

    t2 = run_tournament(test_profile(), force=True, n_workers=2, log=lambda *_: None)
    assert t2["n_cached"] == t2["n_runs"]
    assert t2["mirage_gap"] == tournament["mirage_gap"]


def test_replay_matches_hashes(tournament):
    from mirage.manifest import replay
    from tests.conftest import test_profile

    runs = pl.read_parquet(artifacts_dir() / "tournament" / "runs.parquet")
    rid = runs.filter(pl.col("algo") == "twap")["run_id"][0]
    r = replay(rid, test_profile())
    assert r["match"], r
    with pytest.raises(FileNotFoundError):
        replay("zz-no-such-run", test_profile())


def test_exports_figures_readme(tournament, tmp_path, monkeypatch):
    import mirage.export.dashboard as D
    import mirage.figures.render as F
    from mirage.bench import replay_bench
    from mirage.report.readme import render
    from tests.conftest import test_profile

    prof = test_profile()
    from mirage.util import write_json

    write_json(artifacts_dir() / "bench" / "bench.json",
               {"machine": {"machine": "test", "cpu_count": 1, "memory_gb": 1}, "build": {"compiler": "c", "build_type": "R"},
                "git_sha": "x", "cpp": {"benchmarks": [{"name": "BM_X", "real_time": 1.0, "time_unit": "ns",
                                                         "items_per_second": 1e6}]},
                "replay_real_data": replay_bench(prof)})
    out = D.export(prof, out_dir=tmp_path / "data")
    assert {"overview", "tournament", "fidelity", "calibration", "rl", "theatre"} <= set(out["written"])
    th = read_json(tmp_path / "data" / "theatre.json")
    assert th["counterfactual"]["filled_lots"] > 0 and th["historical"]["filled_lots"] == 0
    monkeypatch.setattr(F, "IMG", tmp_path / "img")
    monkeypatch.setattr(F, "REPO_ROOT", tmp_path)
    files = F.render_all(prof)
    names = {p.rsplit("/", 1)[-1] for p in files}
    assert {"mirage_gap.png", "fidelity_card.png", "tca_decomposition.png", "markouts.png", "hawkes_qq.png",
            "impact_sqrt_law.png", "rl_training.png", "benchmarks.png", "banner.svg"} <= names
    readme = render(prof, out=tmp_path / "README.md")
    text = readme.read_text()
    assert "mirage gap" in text.lower() and "GENERATED" in text


def test_cli_smoke(tournament):
    from mirage.cli import app

    r = CliRunner().invoke(app, ["--help"])
    assert r.exit_code == 0 and "tournament" in r.output
