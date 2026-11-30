"""Derive point-process events and taker orders from the normalised tables."""

from __future__ import annotations

import numpy as np
import polars as pl

BUY_MO, SELL_MO, LIMIT, CANCEL = 0, 1, 2, 3


def taker_orders(trades: pl.DataFrame) -> pl.DataFrame:
    """Collapse aggTrades rows of one taker order (same ms, same aggressor, consecutive)
    into one row: ts, aggressor, qty (lots), vwap_px (ticks), first_px, last_px, levels."""
    t = trades.sort(["ts", "agg_id"])
    brk = (pl.col("ts") != pl.col("ts").shift(1)) | (pl.col("aggressor") != pl.col("aggressor").shift(1))
    t = t.with_columns(gid=brk.fill_null(True).cum_sum())
    return t.group_by("gid", maintain_order=True).agg(
        ts=pl.col("ts").first(), aggressor=pl.col("aggressor").first(), qty=pl.col("qty").sum(),
        notional=(pl.col("px") * pl.col("qty")).sum(), first_px=pl.col("px").first(), last_px=pl.col("px").last(),
        levels=pl.len(),
    ).with_columns(vwap_px=pl.col("notional") / pl.col("qty")).drop("gid", "notional")


def touch_events(bbo: pl.DataFrame, takers: pl.DataFrame) -> pl.DataFrame:
    """Limit (touch size up, same price) and cancel (touch size down, same price, no trade
    hitting that side in the same millisecond) events at the touch, both sides merged."""
    hit = takers.select("ts", "aggressor")
    out = []
    for _side, px, q, hit_by in (("bid", "bid", "bid_qty", 1), ("ask", "ask", "ask_qty", 0)):
        b = bbo.select("ts", px, q).with_columns(
            dp=pl.col(px).diff(), dq=pl.col(q).diff()).filter(pl.col("dp") == 0)
        hits = hit.filter(pl.col("aggressor") == hit_by).select("ts").unique().with_columns(hit=pl.lit(True))
        b = b.join(hits, on="ts", how="left").with_columns(pl.col("hit").fill_null(False))
        lim = b.filter(pl.col("dq") > 0).select("ts", typ=pl.lit(LIMIT), size=pl.col("dq"))
        can = b.filter((pl.col("dq") < 0) & ~pl.col("hit")).select("ts", typ=pl.lit(CANCEL), size=-pl.col("dq"))
        out += [lim, can]
    return pl.concat(out).sort("ts")


def hawkes_stream(bbo: pl.DataFrame, trades: pl.DataFrame, t0: int, t1: int, rng: np.random.Generator,
                  include_touch: bool = True) -> tuple[np.ndarray, np.ndarray, float]:
    """Event times (seconds from t0, jittered inside the millisecond) and types in [t0, t1)."""
    tk = taker_orders(trades.filter((pl.col("ts") >= t0) & (pl.col("ts") < t1)))
    parts = [tk.select("ts", typ=pl.col("aggressor").cast(pl.Int32))]
    if include_touch:
        b = bbo.filter((pl.col("ts") >= t0) & (pl.col("ts") < t1))
        parts.append(touch_events(b, tk).select("ts", pl.col("typ").cast(pl.Int32)))
    ev = pl.concat(parts).sort("ts")
    ts = (ev["ts"].to_numpy() - t0).astype(np.float64) / 1e9
    ts = ts + rng.uniform(0.0, 1e-3, size=ts.size)  # break millisecond ties deterministically
    order = np.argsort(ts, kind="stable")
    return ts[order], ev["typ"].to_numpy()[order].astype(np.int32), (t1 - t0) / 1e9
