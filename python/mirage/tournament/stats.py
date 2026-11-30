"""Paired bootstrap statistics for the tournament."""

from __future__ import annotations

from typing import Any

import numpy as np
import polars as pl

PAIR_KEYS = ["date", "size_pct_adv", "side", "start_hour", "seed"]


def boot_mean_ci(x: np.ndarray, n_boot: int, seed: int, alpha: float = 0.05) -> tuple[float, float, float]:
    x = np.asarray(x, dtype=np.float64)
    x = x[np.isfinite(x)]
    if x.size == 0:
        return float("nan"), float("nan"), float("nan")
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, x.size, size=(n_boot, x.size))
    m = x[idx].mean(axis=1)
    return float(x.mean()), float(np.quantile(m, alpha / 2)), float(np.quantile(m, 1 - alpha / 2))


def paired(df: pl.DataFrame, a_filter: dict[str, Any], b_filter: dict[str, Any], keys: list[str], col: str) -> np.ndarray:
    """Differences ``col(a) - col(b)`` on rows matched by ``keys``."""
    def sel(f: dict[str, Any]) -> pl.DataFrame:
        q = df
        for k, v in f.items():
            q = q.filter(pl.col(k) == v)
        return q.select([*keys, col])

    j = sel(a_filter).join(sel(b_filter), on=keys, suffix="_b")
    return (j[col] - j[f"{col}_b"]).to_numpy()


def summarise(df: pl.DataFrame, n_boot: int, seed: int = 0, metric: str = "cost_bps") -> dict[str, Any]:
    """Leaderboard, mirage gap, rankings and pairwise matrix on ``metric`` (default: cost =
    IS + completion; Perold IS is reported alongside)."""
    algos = sorted(df["algo"].unique().to_list())
    rhos = sorted(df["rho"].unique().to_list())
    out: dict[str, Any] = {"algos": algos, "rhos": rhos, "n_runs": df.height, "metric": metric}
    # per algo x rho
    table = []
    for a in algos:
        for r in rhos:
            sub = df.filter((pl.col("algo") == a) & (pl.col("rho") == r))
            m, lo, hi = boot_mean_ci(sub[metric].to_numpy(), n_boot, seed)
            pm, plo, phi = boot_mean_ci(sub["is_bps"].to_numpy(), n_boot, seed)
            row = {"algo": a, "rho": r, "n": sub.height, "cost_mean": m, "cost_lo": lo, "cost_hi": hi,
                   "is_mean": pm, "is_lo": plo, "is_hi": phi, "risk_std_bps": float(sub[metric].std()),
                   "is_std": float(sub["is_bps"].std())}
            for c in ("completion_bps", "spread_bps", "impact_bps", "timing_bps", "opportunity_bps", "fees_bps", "vwap_slippage_bps",
                      "fill_rate", "passive_fill_ratio", "participation", "markout_1", "markout_10", "markout_60",
                      "markout_300"):
                if c in sub.columns:
                    row[c] = float(sub[c].drop_nulls().mean()) if sub[c].drop_nulls().len() else None
            table.append(row)
    out["table"] = table
    # mirage gap: IS(rho = max) - IS(rho = 0), paired over the market scenario
    gap = []
    r0, r1 = min(rhos), max(rhos)
    for a in algos:
        d = paired(df, {"algo": a, "rho": r1}, {"algo": a, "rho": r0}, PAIR_KEYS, metric)
        m, lo, hi = boot_mean_ci(d, n_boot, seed)
        dp = paired(df, {"algo": a, "rho": r1}, {"algo": a, "rho": r0}, PAIR_KEYS, "is_bps")
        pm, plo, phi = boot_mean_ci(dp, n_boot, seed)
        row = {"algo": a, "gap_bps": m, "lo": lo, "hi": hi, "n_pairs": int(d.size), "rho_hi": r1, "rho_lo": r0,
               "gap_is_bps": pm, "gap_is_lo": plo, "gap_is_hi": phi}
        for r in rhos:
            if r not in (r0,):
                dd = paired(df, {"algo": a, "rho": r}, {"algo": a, "rho": r0}, PAIR_KEYS, metric)
                row[f"gap_rho_{r}"] = float(np.nanmean(dd)) if dd.size else None
        gap.append(row)
    out["mirage_gap"] = gap
    # ranking per rho with paired differences vs the best algo
    ranking = {}
    for r in rhos:
        means = {a: float(df.filter((pl.col("algo") == a) & (pl.col("rho") == r))[metric].mean()) for a in algos}
        order = sorted(algos, key=lambda a: means[a])
        best = order[0]
        rows = []
        for a in order:
            if a == best:
                rows.append({"algo": a, "cost_mean": means[a], "diff_vs_best": 0.0, "lo": 0.0, "hi": 0.0,
                             "significant": False})
                continue
            d = paired(df, {"algo": a, "rho": r}, {"algo": best, "rho": r}, PAIR_KEYS, metric)
            m, lo, hi = boot_mean_ci(d, n_boot, seed)
            rows.append({"algo": a, "cost_mean": means[a], "diff_vs_best": m, "lo": lo, "hi": hi,
                         "significant": bool(lo > 0)})
        ranking[str(r)] = rows
    out["ranking"] = ranking
    # pairwise matrix at the top rho (algo row minus algo column)
    mat: dict[str, dict[str, Any]] = {}
    for a in algos:
        mat[a] = {}
        for b in algos:
            if a == b:
                mat[a][b] = None
                continue
            d = paired(df, {"algo": a, "rho": r1}, {"algo": b, "rho": r1}, PAIR_KEYS, metric)
            m, lo, hi = boot_mean_ci(d, n_boot, seed)
            mat[a][b] = {"mean": m, "lo": lo, "hi": hi}
    out["pairwise_rho_hi"] = mat
    # by size
    out["by_size"] = [
        {"algo": a, "rho": r, "size_pct_adv": s,
         "cost_mean": float(df.filter((pl.col("algo") == a) & (pl.col("rho") == r) & (pl.col("size_pct_adv") == s))[metric].mean())}
        for a in algos for r in rhos for s in sorted(df["size_pct_adv"].unique().to_list())
    ]
    return out
