"""Transaction cost analysis.

Implementation shortfall vs the arrival mid (Perold), in bps of the arrival notional of
the *parent* order, decomposed exactly as

    IS = spread + impact + timing + opportunity + fees

per fill i with simulated mid m_i, historical (counterfactual, no-trading) mid h_i and
arrival mid m_0:

    spread      = s * q_i * (p_i - m_i)        price paid vs the prevailing mid
    impact      = s * q_i * (m_i - h_i)        mid displacement caused by us (0 when rho = 0)
    timing      = s * q_i * (h_i - m_0)        market drift that happened anyway
    opportunity = s * (X - Q) * (m_T - m_0)    unexecuted residual valued at the end mid

Perold's opportunity term charges an unfilled residual only the mid move, so an algo that
simply does not finish looks cheap. Every parent order here must be completed (POV by
design may not), so the primary metric is

    cost = IS + completion,   completion = R * half_spread + b * R^2   (R = residual in BTC)

the cost of completing the residual immediately at the calibrated temporary-impact slope
``b`` (USD per BTC per BTC, the Almgren-Chriss eta from the training days) and the mean
spread. Both ``is_bps`` (Perold) and ``cost_bps`` are reported.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from mirage.engine import ExecResult, mid_at


def completion_cost(residual_lots: float, tick: float, lot: float) -> float:
    """Cost (tick*lot units) of completing ``residual_lots`` now; see the module docstring."""
    from mirage.algos.base import calibration_value

    if residual_lots <= 0:
        return 0.0
    mk = calibration_value("market", {})
    b = float(mk.get("temp_impact_usd_per_btc_per_btc", 0.0))
    half_spread_usd = 0.5 * float(mk.get("spread_mean_ticks", 1.0)) * tick
    R = residual_lots * lot
    return (R * half_spread_usd + b * R * R) / (tick * lot)


def historical_mid_at(bbo_ts: np.ndarray, bbo_mid2: np.ndarray, ts: np.ndarray) -> np.ndarray:
    i = np.clip(np.searchsorted(bbo_ts, ts, side="right") - 1, 0, bbo_ts.size - 1)
    return bbo_mid2[i].astype(np.float64)


def tca(res: ExecResult, hist_bbo: tuple[np.ndarray, np.ndarray] | None = None) -> dict[str, Any]:
    sp = res.spec
    s = 1.0 if sp.side == 0 else -1.0
    X = float(sp.qty)
    m0 = res.arrival_mid2 / 2.0
    f = res.fills
    q = f["qty"].astype(np.float64)
    p = f["px"].astype(np.float64)
    ts = f["ts"].astype(np.int64)
    Q = float(q.sum())
    notional0 = X * m0
    out: dict[str, Any] = {"qty": X, "filled": Q, "fill_rate": Q / X if X else 0.0}
    if Q > 0:
        avg = float((p * q).sum() / Q)
        mi = mid_at(res.mids, ts) / 2.0 if res.mids else np.full(q.size, m0)
        hi = historical_mid_at(hist_bbo[0], hist_bbo[1], ts) / 2.0 if hist_bbo is not None else mi
        spread = float(s * (q * (p - mi)).sum())
        impact = float(s * (q * (mi - hi)).sum())
        timing = float(s * (q * (hi - m0)).sum())
        maker = f["maker"].astype(bool)
        out["avg_px"] = avg
        out["passive_fill_ratio"] = float(q[maker].sum() / Q)
        mk = {}
        for h in sp.markout_s:
            mh = mid_at(res.mids, ts + int(h * 1e9)) / 2.0 if res.mids else np.full(q.size, np.nan)
            mk[str(int(h))] = float(s * (q * (mh - p) / p).sum() / Q * 1e4)
        out["markouts_bps"] = mk
    else:
        spread = impact = timing = 0.0
        out["avg_px"] = None
        out["passive_fill_ratio"] = 0.0
        out["markouts_bps"] = {str(int(h)): None for h in sp.markout_s}
    mT = res.end_mid2 / 2.0
    opportunity = float(s * (X - Q) * (mT - m0))
    # fees are in quote currency; prices are ticks and sizes lots -> convert to tick*lot units
    fees_ticks = float(f["fee"].sum()) / (res.tick * res.lot)
    bps = 1e4 / notional0 if notional0 else 0.0
    comp = {"spread": spread * bps, "impact": impact * bps, "timing": timing * bps,
            "opportunity": opportunity * bps, "fees": fees_ticks * bps}
    out["components_bps"] = comp
    out["is_bps"] = float(sum(comp.values()))
    out["completion_bps"] = completion_cost(X - Q, res.tick, res.lot) * bps
    out["cost_bps"] = out["is_bps"] + out["completion_bps"]
    mkt_vwap = res.public_notional / res.public_volume if res.public_volume > 0 else None
    out["market_vwap"] = mkt_vwap
    out["vwap_slippage_bps"] = (float(s * (out["avg_px"] - mkt_vwap) / mkt_vwap * 1e4)
                                if (Q > 0 and mkt_vwap) else None)
    out["participation"] = Q / (Q + res.public_volume) if (Q + res.public_volume) > 0 else 0.0
    out["orders_sent"] = res.orders_sent
    out["rejects"] = res.rejects
    return out

