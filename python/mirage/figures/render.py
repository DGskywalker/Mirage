"""`mirage figures`: README figures (output/figures/) in one consistent dark style, plus the
programmatic hero banner. Every figure is drawn from artifacts of real runs."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from cycler import cycler  # noqa: E402

from mirage.util import REPO_ROOT, artifacts_dir, read_json  # noqa: E402

IMG = REPO_ROOT / "output" / "figures"
BG, PANEL, GRID, FG, MUTED = "#0d1117", "#11161d", "#222a35", "#d6dde6", "#7d8794"
CYAN = "#22d3ee"
SERIES = ["#22d3ee", "#a78bfa", "#f59e0b", "#34d399", "#f472b6", "#94a3b8"]
STATUS = {"pass": "#34d399", "warn": "#f59e0b", "fail": "#f87171", "not_evaluated": "#64748b"}
ALGO_LABEL = {"twap": "TWAP", "vwap": "VWAP", "pov": "POV", "almgren_chriss": "Almgren–Chriss", "rl": "RL (PPO)"}


def style() -> None:
    plt.rcParams.update({
        "figure.facecolor": BG, "axes.facecolor": PANEL, "savefig.facecolor": BG, "axes.edgecolor": GRID,
        "axes.labelcolor": FG, "axes.titlecolor": FG, "xtick.color": MUTED, "ytick.color": MUTED, "text.color": FG,
        "grid.color": GRID, "axes.grid": True, "grid.linewidth": 0.6, "font.family": "DejaVu Sans",
        "font.size": 10, "axes.titlesize": 12, "axes.titleweight": "bold", "axes.spines.top": False,
        "axes.spines.right": False, "legend.frameon": False, "axes.prop_cycle": cycler(color=SERIES),
        "figure.dpi": 110, "savefig.dpi": 150,
    })


def _save(fig, name: str, foot: str | None = None) -> Path:
    IMG.mkdir(parents=True, exist_ok=True)
    if foot:
        fig.text(0.01, 0.01, foot, color=MUTED, fontsize=7.5, ha="left", va="bottom")
    p = IMG / name
    fig.savefig(p, bbox_inches="tight", pad_inches=0.25)
    plt.close(fig)
    return p


def _stamp(t: dict[str, Any]) -> str:
    return (f"{t['stamp']} · profile {t['profile']} · held-out {', '.join(t['held_out_days'])} · {t['n_runs']} runs · "
            f"git {t['git_sha'][:10]}")


def mirage_gap(t: dict[str, Any]) -> Path:
    g = sorted(t["mirage_gap"], key=lambda r: r["gap_bps"])
    fig, ax = plt.subplots(figsize=(8, 3.8))
    y = np.arange(len(g))
    vals = [r["gap_bps"] for r in g]
    err = np.array([[r["gap_bps"] - r["lo"] for r in g], [r["hi"] - r["gap_bps"] for r in g]])
    ax.barh(y, vals, color=CYAN, alpha=0.85, height=0.55)
    ax.errorbar(vals, y, xerr=err, fmt="none", ecolor=FG, capsize=4, lw=1)
    ax.set_yticks(y, [ALGO_LABEL.get(r["algo"], r["algo"]) for r in g])
    for yi, r in zip(y, g, strict=False):
        ax.text(r["hi"] + 0.3, float(yi), f"{r['gap_bps']:+.1f} bps", va="center", color=FG, fontsize=9)
    ax.axvline(0, color=MUTED, lw=0.8)
    ax.set_xlabel(f"execution cost, ρ={g[0]['rho_hi']:g} minus ρ={g[0]['rho_lo']:g} (bps, 95% paired bootstrap CI)")
    ax.set_title("The mirage gap: cost that naive replay does not see")
    ax.grid(axis="y", visible=False)
    return _save(fig, "mirage_gap.png", _stamp(t))


def tca_decomposition(t: dict[str, Any]) -> Path:
    rows = [r for r in t["table"]]
    algos = t["algos"]
    rhos = t["rhos"]
    comps = ["spread_bps", "impact_bps", "timing_bps", "opportunity_bps", "fees_bps", "completion_bps"]
    fig, ax = plt.subplots(figsize=(10, 4.2))
    width = 0.8 / len(rhos)
    for ri, rho in enumerate(rhos):
        x = np.arange(len(algos)) + ri * width - 0.4 + width / 2
        pos = np.zeros(len(algos))
        neg = np.zeros(len(algos))
        for ci, c in enumerate(comps):
            v = np.array([next(r[c] for r in rows if r["algo"] == a and r["rho"] == rho) or 0.0 for a in algos])
            base = np.where(v >= 0, pos, neg)
            ax.bar(x, v, width * 0.92, bottom=base, color=SERIES[ci], alpha=0.35 + 0.65 * (ri + 1) / len(rhos),
                   label=c.replace("_bps", "") if ri == len(rhos) - 1 else None)
            pos = np.where(v >= 0, pos + v, pos)
            neg = np.where(v < 0, neg + v, neg)
        for xi, a in zip(x, algos, strict=False):
            m = next(r["cost_mean"] for r in rows if r["algo"] == a and r["rho"] == rho)
            ax.plot(xi, m, "o", color=FG, ms=3.5)
            ax.text(xi, ax.get_ylim()[0] if False else max(pos[list(algos).index(a)], m) + 0.4, f"ρ{rho:g}",
                    ha="center", fontsize=7, color=MUTED)
    ax.set_xticks(np.arange(len(algos)), [ALGO_LABEL.get(a, a) for a in algos])
    ax.axhline(0, color=MUTED, lw=0.8)
    ax.set_ylabel("bps of arrival notional")
    ax.set_title("Cost decomposition (dots: total cost = IS + completion)")
    ax.legend(ncol=6, loc="upper left", fontsize=8)
    return _save(fig, "tca_decomposition.png", _stamp(t))


def markouts(t: dict[str, Any]) -> Path:
    hs = [int(float(h)) for h in t["grid"].get("markout_s", [1, 10, 60, 300])]
    fig, axes = plt.subplots(1, len(t["rhos"]), figsize=(11, 3.6), sharey=True)
    axes = np.atleast_1d(axes)
    for ax, rho in zip(axes, t["rhos"], strict=False):
        for i, a in enumerate(t["algos"]):
            r = next(x for x in t["table"] if x["algo"] == a and x["rho"] == rho)
            ys = [r.get(f"markout_{h}") for h in hs]
            if any(y is None for y in ys):
                continue
            ax.plot(hs, ys, "-o", ms=3, color=SERIES[i % len(SERIES)], label=ALGO_LABEL.get(a, a))
        ax.set_xscale("log")
        ax.axhline(0, color=MUTED, lw=0.8)
        ax.set_title(f"ρ = {rho:g}")
        ax.set_xlabel("horizon after fill (s)")
    axes[0].set_ylabel("markout (bps, + = favourable)")
    if axes[-1].get_legend_handles_labels()[0]:
        axes[-1].legend(fontsize=8)
    fig.suptitle("Fill markouts", color=FG, fontweight="bold")
    return _save(fig, "markouts.png", _stamp(t))


def fidelity_card(f: dict[str, Any]) -> Path:
    card = f["card"]
    s = f["series"]
    names = list(card)
    fig = plt.figure(figsize=(12, 6.6))
    gs = fig.add_gridspec(3, 4, hspace=0.6, wspace=0.35)
    titles = {"fat_tails": "Fat tails (1-min returns)", "vol_clustering": "Volatility clustering",
              "no_linear_acf": "No linear autocorrelation", "sign_long_memory": "Order-sign long memory",
              "sqrt_impact": "Square-root impact", "spread": "Spread distribution", "depth": "Touch depth",
              "seasonality": "Intraday seasonality"}
    for i, k in enumerate(names):
        ax = fig.add_subplot(gs[i // 4, i % 4])
        v = card[k]
        col = STATUS.get(v["status"], MUTED)
        ax.set_title(titles.get(k, k), fontsize=9.5)
        if k == "fat_tails" and s["real"]["return_quantiles"]:
            ax.plot(s["real"]["return_quantiles"], s["sim"]["return_quantiles"], ".", ms=2, color=CYAN)
            lim = max(abs(np.array(s["real"]["return_quantiles"])).max(), 1)
            ax.plot([-lim, lim], [-lim, lim], color=MUTED, lw=0.8)
            ax.set_xlabel("real quantile (σ)", fontsize=8)
            ax.set_ylabel("sim quantile (σ)", fontsize=8)
        elif k in ("vol_clustering", "no_linear_acf", "sign_long_memory"):
            key = {"vol_clustering": "abs_acf", "no_linear_acf": "lin_acf", "sign_long_memory": "sign_acf"}[k]
            ax.plot(np.arange(1, len(s["real"][key]) + 1), s["real"][key], color=MUTED, lw=1.2, label="real")
            ax.plot(np.arange(1, len(s["sim"][key]) + 1), s["sim"][key], color=CYAN, lw=1.2, label="sim")
            if k == "sign_long_memory":
                ax.set_xscale("log")
            ax.set_xlabel("lag", fontsize=8)
        elif k == "sqrt_impact" and v.get("points"):
            x = [p["pct_adv"] for p in v["points"]]
            y = [p["impact_bps"] for p in v["points"]]
            ax.loglog(x, np.maximum(y, 1e-3), "o", color=CYAN, ms=4)
            ax.set_xlabel("Q / ADV (%)", fontsize=8)
        elif k in ("spread", "depth"):
            e = np.array(v["hist_edges"])
            c = (e[:-1] + e[1:]) / 2
            ax.step(c, v["real_hist"], where="mid", color=MUTED, label="real")
            ax.step(c, v["sim_hist"], where="mid", color=CYAN, label="sim")
            if k == "spread":
                ax.set_xlim(0.5, 8)
        elif k == "seasonality":
            hr = np.arange(24)
            rv = np.array(s["real"]["hourly_volume"], dtype=float)
            sv = np.array(s["sim"]["hourly_volume"], dtype=float)
            ax.plot(hr, rv / np.nansum(rv), color=MUTED, label="real")
            ax.plot(hr, sv / np.nansum(sv), color=CYAN, label="sim")
            ax.set_xlabel("hour (UTC)", fontsize=8)
        ax.tick_params(labelsize=7)
        ax.text(0.98, 0.95, v["status"].upper().replace("_", " "), transform=ax.transAxes, ha="right", va="top",
                color=col, fontweight="bold", fontsize=8.5)
        if v.get("critical"):
            ax.text(0.02, 0.95, "critical", transform=ax.transAxes, ha="left", va="top", color=MUTED, fontsize=7)
    ax = fig.add_subplot(gs[2, :])
    ax.axis("off")
    verdict = "CERTIFIED" if f["certified"] else "NOT CERTIFIED"
    ax.text(0.0, 0.6, f"Hybrid report card (ρ = 1, agents on, held-out {', '.join(f['held_out_days'])}): {verdict}",
            color=STATUS["pass"] if f["certified"] else STATUS["fail"], fontsize=12, fontweight="bold")
    syn = f["synthetic_card"]
    ax.text(0.0, 0.25, "Synthetic mode (informational, agents only): " +
            ", ".join(f"{k} {v['status']}" for k, v in syn.items()), color=MUTED, fontsize=8.5, wrap=True)
    fig.suptitle("Fidelity report card — pre-registered thresholds (docs/design/08)", color=FG, fontweight="bold")
    return _save(fig, "fidelity_card.png", f"profile {f['profile']} · git {f['git_sha'][:10]}")


def hawkes_qq(h: dict[str, Any]) -> Path:
    g = h["gof"]
    fig, axes = plt.subplots(1, len(g["dims"]), figsize=(12, 3.3))
    axes = np.atleast_1d(axes)
    th = np.array(g["exp_quantiles"])
    for ax, (name, d) in zip(axes, g["dims"].items(), strict=False):
        ax.plot(th, d["qq_poisson"], color=MUTED, lw=1.2, label=f"Poisson (KS {d['ks_poisson']:.3f})")
        ax.plot(th, d["qq_hawkes"], color=CYAN, lw=1.5, label=f"Hawkes (KS {d['ks_hawkes']:.3f})")
        ax.plot(th, th, color=FG, lw=0.6, ls="--")
        ax.set_title(name.replace("_", " "))
        ax.set_xlabel("Exp(1) quantile")
        ax.legend(fontsize=7.5, loc="upper left")
    axes[0].set_ylabel("residual quantile")
    fig.suptitle(f"Hawkes time-rescaling residuals (4-D, branching ratio {h['branching_ratio']:.2f}, "
                 f"{h['n_events']:,} events)", color=FG, fontweight="bold")
    return _save(fig, "hawkes_qq.png", "training days only")


def impact_sqrt(f: dict[str, Any], prop: dict[str, Any] | None) -> Path:
    v = f["card"]["sqrt_impact"]
    fig, axes = plt.subplots(1, 2, figsize=(11, 3.8))
    ax = axes[0]
    pts = v.get("points", [])
    x = np.array([p["pct_adv"] for p in pts])
    y = np.array([p["impact_bps"] for p in pts])
    se = np.array([p["se"] for p in pts])
    ax.errorbar(x, y, yerr=1.96 * se, fmt="o", color=CYAN, capsize=3)
    if x.size >= 2 and np.all(y > 0):
        c = np.exp(np.mean(np.log(y) - v["exponent"] * np.log(x)))
        xx = np.geomspace(x.min(), x.max(), 50)
        ax.plot(xx, c * xx ** v["exponent"], color=CYAN, lw=1, label=f"fit: exponent {v['exponent']:.2f}")
        c5 = np.exp(np.mean(np.log(y) - 0.5 * np.log(x)))
        ax.plot(xx, c5 * xx**0.5, color=MUTED, ls="--", lw=1, label="square root (0.5)")
    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xlabel("metaorder size Q / ADV (%)")
    ax.set_ylabel("peak impact vs no-trade twin (bps)")
    ax.set_title(f"Metaorder impact in the simulator ({v['status']})")
    ax.legend(fontsize=8)
    ax = axes[1]
    if prop:
        G = np.array(prop["G"])
        lag = np.arange(1, G.size + 1)
        ax.plot(lag, G, color=MUTED, lw=1, label="empirical G (NNLS)")
        fp = prop["fit"]
        ax.plot(lag, fp["g0_ticks"] * (1 + lag / fp["tau0_trades"]) ** (-fp["beta"]), color=CYAN, lw=1.5,
                label=f"power law β={fp['beta']:.2f} (theory (1−γ)/2={prop['beta_theory']:.2f})")
        ax.set_xscale("log")
        ax.set_xlabel("lag (trades)")
        ax.set_ylabel("G (ticks)")
        ax.set_title("Propagator kernel (training days)")
        ax.legend(fontsize=8)
    return _save(fig, "impact_sqrt_law.png", f"git {f['git_sha'][:10]}")


def rl_training(rl: dict[str, Any]) -> Path:
    fig, axes = plt.subplots(1, 2, figsize=(11, 3.8))
    ax = axes[0]
    for i, s in enumerate(rl["seeds"]):
        h = s["history"]
        ax.plot([x["steps"] for x in h], [x["mean_return_bps"] for x in h], color=SERIES[i % len(SERIES)],
                label=f"seed {s['seed']}" + (" (selected)" if s["seed"] == rl["selected_seed"] else ""))
    ax.set_xlabel("environment steps")
    ax.set_ylabel("episode return (−cost, bps), last 20")
    ax.set_title("PPO training (training days)")
    ax.legend(fontsize=8)
    ax = axes[1]
    labels = [f"seed {s['seed']}" for s in rl["seeds"]] + ["TWAP"]
    vals = [s["test_is_bps"] for s in rl["seeds"]] + [rl["twap_test_is_bps"]]
    cols = [CYAN if s["seed"] == rl["selected_seed"] else SERIES[1] for s in rl["seeds"]] + [MUTED]
    ax.bar(labels, vals, color=cols)
    ax.set_ylabel("mean cost on held-out days (bps)")
    d = rl["rl_minus_twap_test_bps"]
    ax.set_title(f"Held-out: RL − TWAP = {d['mean']:+.2f} bps [{d['ci95'][0]:+.2f}, {d['ci95'][1]:+.2f}]")
    return _save(fig, "rl_training.png", f"held-out {', '.join(rl['held_out_days'])} · {rl['n_test_episodes']} episodes")


def benchmarks(b: dict[str, Any]) -> Path:
    rows = b["cpp"]["benchmarks"]
    fig, axes = plt.subplots(1, 2, figsize=(11, 3.6))
    ax = axes[0]
    names, rates = [], []
    for r in rows:
        rate = r.get("events_per_sec") or r.get("items_per_second")
        if rate:
            names.append(r["name"].replace("BM_", ""))
            rates.append(rate / 1e6)
    ax.barh(names, rates, color=CYAN)
    ax.set_xlabel("million events (items) / s")
    ax.set_title("C++ microbenchmarks (SYNTHETIC inputs)")
    ax = axes[1]
    rr = b["replay_real_data"]
    ax.bar(["ρ = 0", "ρ = 1"], [rr["rho_0.0"]["events_per_s"] / 1e6, rr["rho_1.0"]["events_per_s"] / 1e6],
           color=[SERIES[1], CYAN])
    ax.set_ylabel("million events / s")
    ax.set_title(f"Real-data replay, 1 h of {rr['date']}")
    m = b["machine"]
    return _save(fig, "benchmarks.png", f"{m.get('cpu', m['machine'])} · {m.get('memory_gb', '?')} GB · "
                                        f"{b['build']['compiler']} {b['build']['build_type']}")


def orderbook_heatmap(th: dict[str, Any]) -> Path:
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.2), sharey=True)
    lv = int(th["levels"])
    for ax, name in zip(axes, ("historical", "counterfactual"), strict=False):
        d = th[name]
        frames = d["frames"]
        T = len(frames)
        span = 2 * lv + 20
        H = np.zeros((span, T))
        off = (th["counterfactual"]["px0"] or 0) - (d["px0"] or 0) if name == "historical" else 0
        for j, fr in enumerate(frames):
            if fr is None:
                continue
            for side in ("b", "a"):
                for p, q in fr[side]:
                    i = int(p - off) + span // 2
                    if 0 <= i < span:
                        H[i, j] += q
        dt = th["step_ms"] / 1000.0
        ext = [0, T * dt, -span // 2, span // 2]
        ax.imshow(np.log1p(H), aspect="auto", origin="lower", extent=ext, cmap="mako" if "mako" in plt.colormaps()
                  else "viridis", interpolation="nearest")
        t = np.arange(len(d["mid"])) * dt
        ax.plot(t, np.array(d["mid"]) - off, color="white", lw=0.6, alpha=0.8)
        if d["fills"]:
            fx = [f[0] for f in d["fills"]]
            fy = [f[1] - off for f in d["fills"]]
            ax.scatter(fx, fy, s=6, color="#f472b6", label="our fills", zorder=3)
            ax.legend(fontsize=8, loc="upper left")
        ax.set_title(f"{name} ({'ρ=0, no order' if name == 'historical' else 'ρ=1, VWAP buy'})")
        ax.set_xlabel("seconds")
        ax.grid(False)
    axes[0].set_ylabel("ticks from start mid")
    return _save(fig, "orderbook_heatmap.png", f"{th['date']} · {th['minutes']:g} min · depth colour = log(1+lots)")


def architecture() -> Path | None:
    """Render docs/architecture.mmd with mermaid-cli when available."""
    src = REPO_ROOT / "docs" / "architecture.mmd"
    out = IMG / "architecture.png"
    mmdc = shutil.which("mmdc")
    cmd = [mmdc] if mmdc else (["npx", "-y", "@mermaid-js/mermaid-cli@11.4.2"] if shutil.which("npx") else None)
    if cmd is None or not src.exists():
        return None
    cfg = REPO_ROOT / "docs" / "mermaid.json"
    args = [*cmd, "-i", str(src), "-o", str(out), "-b", BG, "-w", "1600", "-t", "dark"]
    if cfg.exists():
        args += ["-c", str(cfg)]
    try:
        subprocess.run(args, check=True, capture_output=True, timeout=300)
    except Exception:
        return None
    return out


def banner(t: dict[str, Any] | None, f: dict[str, Any] | None) -> Path:
    """Hero banner SVG, generated from a deterministic random walk and live headline numbers."""
    rng = np.random.default_rng(7)
    W, H = 1280, 300
    x = np.linspace(0, W, 400)
    y = np.cumsum(rng.standard_t(3, 400)) * 3.0
    y = H * 0.62 - (y - y.mean())
    y2 = y + np.cumsum(np.abs(rng.normal(0, 0.9, 400)))  # the "mirage": reactive path drifts away
    pts = " ".join(f"{a:.1f},{b:.1f}" for a, b in zip(x, y, strict=False))
    pts2 = " ".join(f"{a:.1f},{b:.1f}" for a, b in zip(x, y2, strict=False))
    bars = []
    for i in range(60):
        h = float(abs(rng.normal(0, 1)) * 26 + 4)
        bars.append(f'<rect x="{i * W / 60 + 2:.1f}" y="{H - h:.1f}" width="{W / 60 - 4:.1f}" height="{h:.1f}" '
                    f'fill="{CYAN}" opacity="{0.06 + 0.1 * (i % 3 == 0):.2f}"/>')
    sub = "reactive, deterministic limit-order-book simulator for execution research"
    stat = ""
    if t:
        gap = np.mean([g["gap_bps"] for g in t["mirage_gap"]])
        stat = f"mean mirage gap {gap:+.1f} bps · {t['n_runs']} runs · {t['stamp'].lower()}"
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" aria-label="Mirage">
<defs><linearGradient id="g" x1="0" x2="1"><stop offset="0" stop-color="{CYAN}" stop-opacity="0"/><stop offset="0.5" stop-color="{CYAN}" stop-opacity="0.9"/><stop offset="1" stop-color="{CYAN}" stop-opacity="0.2"/></linearGradient></defs>
<rect width="{W}" height="{H}" fill="{BG}"/>
{''.join(bars)}
<polyline points="{pts}" fill="none" stroke="{MUTED}" stroke-width="1.4" opacity="0.7"/>
<polyline points="{pts2}" fill="none" stroke="url(#g)" stroke-width="2.2"/>
<text x="56" y="112" font-family="ui-monospace,SFMono-Regular,Menlo,monospace" font-size="64" font-weight="700" fill="{FG}" letter-spacing="6">MIRAGE</text>
<text x="58" y="150" font-family="ui-sans-serif,Helvetica,Arial" font-size="20" fill="{MUTED}">{sub}</text>
<text x="58" y="182" font-family="ui-monospace,Menlo,monospace" font-size="15" fill="{CYAN}">{stat}</text>
</svg>'''
    IMG.mkdir(parents=True, exist_ok=True)
    p = IMG / "banner.svg"
    p.write_text(svg)
    return p


def render_all(prof: dict[str, Any] | None = None) -> list[str]:
    style()
    A = artifacts_dir()
    out: list[Path | None] = []

    def ld(p: Path) -> Any:
        return read_json(p) if p.exists() else None

    t = ld(A / "tournament" / "summary.json")
    f = ld(A / "fidelity" / "report_card.json")
    h = ld(A / "calibration" / "hawkes.json")
    pr = ld(A / "calibration" / "propagator.json")
    rl = ld(A / "rl" / "summary.json")
    b = ld(A / "bench" / "bench.json")
    th = ld(REPO_ROOT / "dashboard" / "public" / "data" / "theatre.json")
    if th is None and prof is not None and (A / "calibration" / "calibration.json").exists():
        from mirage.export.dashboard import theatre

        th = theatre(prof)
    if t:
        t.setdefault("profile", "?")
        out += [mirage_gap(t), tca_decomposition(t), markouts(t)]
    if f:
        out += [fidelity_card(f), impact_sqrt(f, pr)]
    if h:
        out.append(hawkes_qq(h))
    if rl:
        out.append(rl_training(rl))
    if b:
        out.append(benchmarks(b))
    if th:
        out.append(orderbook_heatmap(th))
    out.append(architecture())
    out.append(banner(t, f))
    return [str(p) for p in out if p is not None]
