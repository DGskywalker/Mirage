"""`mirage` command-line interface (Typer)."""

from __future__ import annotations

import json
import sys

import typer

from mirage.config import load_profile

app = typer.Typer(add_completion=False, no_args_is_help=True, help="Mirage: reactive, deterministic LOB simulator.")
data_app = typer.Typer(no_args_is_help=True, help="Download, normalise and check market data.")
app.add_typer(data_app, name="data")

ProfileOpt = typer.Option("small", "--profile", "-p", help="Profile in configs/profiles/.")


def _echo(obj) -> None:
    typer.echo(json.dumps(obj, indent=2, sort_keys=True, default=str))


@data_app.command("fetch")
def data_fetch(profile: str = ProfileOpt, force: bool = typer.Option(False, help="Re-normalise existing days.")) -> None:
    """Detect availability, download with CHECKSUM verification, normalise, run integrity checks."""
    from mirage.data.pipeline import fetch_and_normalise

    q = fetch_and_normalise(load_profile(profile), force=force)
    _echo(q.get("totals", q))


@data_app.command("check")
def data_check(profile: str = ProfileOpt) -> None:
    """Aggregate integrity results into artifacts/data_quality.json."""
    from mirage.data.pipeline import check

    q = check(load_profile(profile))
    _echo(q.get("totals", q))


@app.command()
def calibrate(profile: str = ProfileOpt) -> None:
    """Fit Hawkes, sizes, propagator, market params and SMM on the training days."""
    from mirage.calibrate.run import calibrate as run

    c = run(load_profile(profile))
    typer.echo(f"ADV {c['adv']['btc']:.0f} BTC; Hawkes branching {c['hawkes']['branching_ratio']:.3f}; "
               f"propagator beta {c['propagator']['fit']['beta']:.3f}; SMM distance {c['smm']['best_distance']:.3f}")


@app.command()
def fidelity(profile: str = ProfileOpt) -> None:
    """Run the stylized-fact certification suite (gates the tournament)."""
    from mirage.fidelity.suite import run_fidelity

    r = run_fidelity(load_profile(profile))
    raise typer.Exit(0 if r["certified"] else 2)


@app.command()
def run(
    algo: str = typer.Option("twap", help="twap | vwap | pov | almgren_chriss | rl"),
    date: str | None = typer.Option(None, help="Day (default: first held-out day)."),
    start_hour: int = typer.Option(9, help="UTC start hour."),
    size_pct_adv: float = typer.Option(0.5, help="Parent size, % of ADV."),
    side: str = typer.Option("buy"),
    rho: float = typer.Option(1.0),
    seed: int = typer.Option(0),
    profile: str = ProfileOpt,
) -> None:
    """Run a single execution and print its TCA; writes a manifest."""
    from mirage.algos import make_algo
    from mirage.calibrate.common import NS, test_days
    from mirage.data.l2approx import day_start_ns
    from mirage.data.load import data_hash
    from mirage.engine import BUY, SELL, ExecSpec, run_execution
    from mirage.manifest import build_manifest, write_manifest
    from mirage.tournament.grid import _hist_mid, algo_params
    from mirage.tournament.tca import tca
    from mirage.util import artifacts_dir, read_json

    prof = load_profile(profile)
    date = date or test_days(prof)[0]
    adv = read_json(artifacts_dir() / "calibration" / "calibration.json")["adv"]["lots"]
    t = prof["tournament"]
    spec = ExecSpec(date=date, t_start=day_start_ns(date) + start_hour * 3600 * NS, horizon_s=float(t["horizon_minutes"]) * 60,
                    side=BUY if side == "buy" else SELL, qty=max(1, int(round(adv * size_pct_adv / 100))), rho=rho,
                    seed=seed, decision_s=float(t["decision_s"]), markout_s=tuple(float(x) for x in t["markout_s"]))
    params = algo_params(prof, algo)
    res = run_execution(prof, spec, make_algo(algo, params))
    man = build_manifest(prof, spec, algo, params, data_hash(prof["instrument"]["symbol"], [date]))
    p = write_manifest(man, {"full_hash": res.full_hash, "market_hash": res.market_hash})
    out = tca(res, _hist_mid(prof["instrument"]["symbol"], date))
    out["manifest"] = str(p)
    out["run_id"] = p.stem
    out["wall_s"] = res.wall_s
    _echo(out)


@app.command("train-rl")
def train_rl(profile: str = ProfileOpt) -> None:
    """Train PPO policies on the training days; evaluate on held-out days."""
    from mirage.rl.train import run_training

    run_training(load_profile(profile))


@app.command()
def tournament(profile: str = ProfileOpt, force: bool = typer.Option(False, help="Run even if fidelity failed "
                                                                                   "(results stamped UNCERTIFIED)."),
               workers: int | None = typer.Option(None)) -> None:
    """Run the full grid, TCA, bootstrap CIs and the mirage gap."""
    from mirage.tournament.grid import run_tournament

    try:
        run_tournament(load_profile(profile), force=force, n_workers=workers)
    except RuntimeError as e:
        typer.echo(str(e), err=True)
        raise typer.Exit(2) from e


@app.command()
def replay(run_id: str = typer.Argument(..., help="Run id (manifest hash, prefix allowed).")) -> None:
    """Re-run a recorded run from its manifest and verify the event-log hashes."""
    from mirage.manifest import replay as do

    r = do(run_id)
    _echo(r)
    raise typer.Exit(0 if r["match"] else 1)


@app.command("verify-determinism")
def verify_determinism(n: int = typer.Option(10, help="Number of sampled runs to replay.")) -> None:
    """Replay a sample of recorded runs and check their event-log hashes bit for bit."""
    from mirage.manifest import verify_sample

    r = verify_sample(n)
    typer.echo(f"{r['matched']}/{r['checked']} runs replayed bit-for-bit ({r['status']})")
    raise typer.Exit(0 if r["status"] == "ok" else 1)


@app.command()
def bench(profile: str = ProfileOpt) -> None:
    """Run the C++ Google Benchmark suite and record results with machine specs."""
    from mirage.bench import run_bench

    _echo(run_bench())


@app.command("export-dashboard")
def export_dashboard(profile: str = ProfileOpt) -> None:
    """Write the dashboard's static JSON data from the artifacts."""
    from mirage.export.dashboard import export

    export(load_profile(profile))


@app.command()
def figures(profile: str = ProfileOpt) -> None:
    """Render the README figures to output/figures/."""
    from mirage.figures.render import render_all

    render_all(load_profile(profile))


@app.command("collect-output")
def collect_output() -> None:
    """Gather all results, figures and screenshots into output/ with an index."""
    from mirage.report.collect import collect

    files = collect()
    typer.echo(f"[collect] {len(files)} result files -> output/")


@app.command()
def readme(profile: str = ProfileOpt) -> None:
    """Render README.md from the Jinja2 template and the latest artifacts."""
    from mirage.report.readme import render

    render(load_profile(profile))


def main() -> None:  # pragma: no cover
    app()


if __name__ == "__main__":  # pragma: no cover
    sys.exit(app())
