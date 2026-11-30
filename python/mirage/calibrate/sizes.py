"""Order-size distributions (lognormal MLE in lots) for taker orders and touch additions."""

from __future__ import annotations

from typing import Any

import numpy as np
from scipy import stats


def lognormal_fit(q: np.ndarray) -> dict[str, Any]:
    q = np.asarray(q, dtype=np.float64)
    q = q[q > 0]
    lq = np.log(q)
    mu, sigma = float(lq.mean()), float(lq.std(ddof=0))
    # KS against the fitted lognormal; sizes are integers, so this is indicative only.
    ks = float(stats.kstest(q, "lognorm", args=(sigma, 0, np.exp(mu))).statistic) if q.size > 10 else float("nan")
    qs = [0.5, 0.9, 0.99]
    return {
        "n": int(q.size), "mu": mu, "sigma": sigma, "mean": float(q.mean()), "median": float(np.median(q)),
        "quantiles": {str(p): float(np.quantile(q, p)) for p in qs},
        "fitted_quantiles": {str(p): float(np.exp(mu + sigma * stats.norm.ppf(p))) for p in qs},
        "ks": ks,
    }
