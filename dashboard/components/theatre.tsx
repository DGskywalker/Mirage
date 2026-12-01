"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Badge } from "@/components/ui/badge";
import type { J } from "@/lib/data";
import { compact, num, short } from "@/lib/format";
import { keepRho } from "@/lib/utils";

type Frame = { b: [number, number][]; a: [number, number][] } | null;
type Run = { px0: number; frames: Frame[]; mid: (number | null)[]; bid: (number | null)[]; ask: (number | null)[]; trades: number[][]; fills: J[]; filled_lots: number; market_hash: string };

const H = 300;

/** Pre-render a depth heatmap (time x price) into an offscreen canvas, one pixel per frame x tick. */
function renderHeat(run: Run, pLo: number, pHi: number, maxQ: number): HTMLCanvasElement {
  const w = run.frames.length, h = pHi - pLo + 1;
  const c = document.createElement("canvas");
  c.width = w;
  c.height = h;
  const ctx = c.getContext("2d")!;
  const img = ctx.createImageData(w, h);
  const lm = Math.log1p(maxQ);
  // each level is drawn at least ~2 display pixels tall so sparse deep levels stay visible
  const half = Math.max(0, Math.ceil(h / H) - 1);
  const put = (x: number, p: number, q: number, bid: boolean) => {
    const v = Math.min(1, Math.log1p(q) / lm);
    for (let dy = -half; dy <= half; dy++) {
      const y = pHi - p + dy;
      if (y < 0 || y >= h) continue;
      const k = (y * w + x) * 4;
      if (img.data[k + 3] > 90 + 165 * v) continue; // keep the brighter level where bands overlap
      // bid: teal ramp, ask: rose ramp; brightness ~ log size
      img.data[k] = bid ? 10 + 30 * v : 90 + 165 * v;
      img.data[k + 1] = bid ? 90 + 165 * v : 30 + 60 * v;
      img.data[k + 2] = bid ? 90 + 130 * v : 60 + 50 * v;
      img.data[k + 3] = 90 + 165 * v;
    }
  };
  run.frames.forEach((f, x) => {
    if (!f) return;
    for (const [dp, q] of f.b) put(x, run.px0 + dp, q, true);
    for (const [dp, q] of f.a) put(x, run.px0 + dp, q, false);
  });
  ctx.putImageData(img, 0, 0);
  return c;
}

function Panel({ title, run, heat, pLo, pHi, t, stepS, tick, showFills, badge }: {
  title: string; run: Run; heat: HTMLCanvasElement; pLo: number; pHi: number; t: number; stepS: number; tick: number; showFills: boolean; badge: React.ReactNode;
}) {
  const ref = useRef<HTMLCanvasElement>(null);
  const draw = useCallback(() => {
    const cv = ref.current;
    if (!cv) return;
    const dpr = window.devicePixelRatio || 1;
    const W = cv.clientWidth;
    cv.width = W * dpr;
    cv.height = H * dpr;
    const ctx = cv.getContext("2d")!;
    ctx.scale(dpr, dpr);
    ctx.fillStyle = "#06090d";
    ctx.fillRect(0, 0, W, H);
    const n = run.frames.length;
    const sx = W / n, sy = H / (pHi - pLo + 1);
    const cut = Math.max(1, Math.min(n, t + 1));
    ctx.imageSmoothingEnabled = false;
    ctx.drawImage(heat, 0, 0, cut, heat.height, 0, 0, cut * sx, H);
    const Y = (p: number) => (pHi - p + 0.5) * sy;
    // touch lines
    for (const [arr, col] of [[run.bid, "#34d399"], [run.ask, "#f87171"]] as const) {
      ctx.strokeStyle = col;
      ctx.lineWidth = 1;
      ctx.beginPath();
      let pen = false;
      for (let i = 0; i < cut; i++) {
        const v = arr[i];
        if (v === null) { pen = false; continue; }
        const x = (i + 0.5) * sx, y = Y(run.px0 + v);
        if (pen) ctx.lineTo(x, y); else { ctx.moveTo(x, y); pen = true; }
      }
      ctx.stroke();
    }
    const tNow = cut * stepS;
    // market prints (white), sized by log quantity
    ctx.fillStyle = "rgba(230,237,243,0.55)";
    for (const tr of run.trades) {
      if (tr[0] > tNow) break;
      const r = Math.min(4, 0.6 + Math.log10(1 + tr[2]) * 0.8);
      ctx.beginPath();
      ctx.arc((tr[0] / stepS) * sx, Y(run.px0 + tr[1]), r, 0, 6.283);
      ctx.fill();
    }
    if (showFills) {
      ctx.strokeStyle = "#22d3ee";
      ctx.fillStyle = "rgba(34,211,238,0.35)";
      ctx.lineWidth = 1.2;
      for (const f of run.fills) {
        if (f[0] > tNow) break;
        const x = (f[0] / stepS) * sx, y = Y(run.px0 + f[1]), r = 2.5 + Math.min(4, Math.log10(1 + f[2]));
        ctx.beginPath();
        ctx.moveTo(x, y - r); ctx.lineTo(x + r, y); ctx.lineTo(x, y + r); ctx.lineTo(x - r, y); ctx.closePath();
        ctx.fill(); ctx.stroke();
      }
    }
    // playhead
    ctx.strokeStyle = "rgba(34,211,238,0.8)";
    ctx.beginPath();
    ctx.moveTo(cut * sx, 0);
    ctx.lineTo(cut * sx, H);
    ctx.stroke();
    // price axis labels
    ctx.fillStyle = "#94a3b4";
    ctx.font = "10px ui-monospace, Menlo, monospace";
    for (let k = 0; k <= 4; k++) {
      const p = pLo + ((pHi - pLo) * k) / 4;
      ctx.fillText((p * tick).toFixed(1), 4, Y(p) - 2);
    }
  }, [run, heat, pLo, pHi, t, stepS, tick, showFills]);
  useEffect(() => {
    draw();
    const ro = new ResizeObserver(draw);
    if (ref.current) ro.observe(ref.current);
    return () => ro.disconnect();
  }, [draw]);
  const f = run.frames[Math.min(t, run.frames.length - 1)];
  const ladder = f ? { b: f.b.slice(0, 8), a: f.a.slice(0, 8) } : null;
  const maxL = ladder ? Math.max(1, ...ladder.b.map((x) => x[1]), ...ladder.a.map((x) => x[1])) : 1;
  return (
    <div className="rounded-lg border border-line bg-panel">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-2.5">
        <h2 className="text-[13px] font-semibold uppercase tracking-wider">{keepRho(title)}</h2>
        {badge}
      </div>
      <div className="flex flex-col gap-3 p-3 md:flex-row">
        <canvas ref={ref} style={{ height: H }} className="w-full min-w-0 flex-1 rounded" aria-label={`${title}: depth heatmap over time`} role="img" />
        <div className="w-full shrink-0 font-mono text-[10px] md:w-44" aria-label="Order book ladder at playhead">
          <div className="mb-1 text-muted">ladder @ {num((t * stepS), 1)}s</div>
          {ladder ? (
            <>
              {[...ladder.a].reverse().map(([dp, q]) => (
                <div key={"a" + dp} className="relative flex justify-between px-1 py-px">
                  <span className="absolute inset-y-0 right-0 bg-down/20" style={{ width: `${(100 * q) / maxL}%` }} />
                  <span className="relative text-down">{((run.px0 + dp) * tick).toFixed(1)}</span>
                  <span className="relative">{compact(q, 0)}</span>
                </div>
              ))}
              <div className="my-0.5 border-t border-line" />
              {ladder.b.map(([dp, q]) => (
                <div key={"b" + dp} className="relative flex justify-between px-1 py-px">
                  <span className="absolute inset-y-0 right-0 bg-up/20" style={{ width: `${(100 * q) / maxL}%` }} />
                  <span className="relative text-up">{((run.px0 + dp) * tick).toFixed(1)}</span>
                  <span className="relative">{compact(q, 0)}</span>
                </div>
              ))}
            </>
          ) : (
            <div className="text-muted">no quote</div>
          )}
        </div>
      </div>
      <div className="flex flex-wrap gap-x-4 gap-y-1 border-t border-line px-4 py-2 text-[11px] text-muted">
        <span>prints {run.trades.length.toLocaleString()}</span>
        <span>our fills {run.fills.length.toLocaleString()} ({compact(run.filled_lots, 1)} lots)</span>
        <span>market hash {short(run.market_hash, 12)}</span>
      </div>
    </div>
  );
}

export function Theatre() {
  const [data, setData] = useState<J | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [t, setT] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(4);
  useEffect(() => {
    fetch("/data/theatre.json")
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then((d) => { setData(d); setT(d.historical.frames.length - 1); })
      .catch((e) => setErr(String(e)));
  }, []);
  const n = data?.historical.frames.length ?? 0;
  const stepS = (data?.step_ms ?? 500) / 1000;
  const view = useMemo(() => {
    if (!data) return null;
    const runs: Run[] = [data.historical, data.counterfactual];
    let lo = Infinity, hi = -Infinity, maxQ = 1;
    for (const r of runs) {
      r.bid.forEach((v) => { if (v !== null) lo = Math.min(lo, r.px0 + v); });
      r.ask.forEach((v) => { if (v !== null) hi = Math.max(hi, r.px0 + v); });
      for (const f of r.frames) if (f) for (const [, q] of [...f.b.slice(0, 10), ...f.a.slice(0, 10)]) maxQ = Math.max(maxQ, q);
    }
    const pad = Math.max(6, Math.round((hi - lo) * 0.12));
    const pLo = lo - pad, pHi = hi + pad;
    return { pLo, pHi, heat: runs.map((r) => renderHeat(r, pLo, pHi, maxQ)) };
  }, [data]);
  useEffect(() => {
    if (!playing) return;
    let raf = 0, last = performance.now();
    const loop = (now: number) => {
      const adv = ((now - last) / 1000) * speed / stepS;
      if (adv >= 1) {
        last = now;
        setT((x) => {
          const nx = Math.min(n - 1, x + Math.floor(adv));
          if (nx >= n - 1) setPlaying(false);
          return nx;
        });
      }
      raf = requestAnimationFrame(loop);
    };
    raf = requestAnimationFrame(loop);
    return () => cancelAnimationFrame(raf);
  }, [playing, speed, n, stepS]);

  if (err) return <div className="rounded-lg border border-line p-6 text-sm text-muted">Theatre data unavailable ({err}). Run <code className="font-mono">mirage export-dashboard</code>.</div>;
  if (!data || !view) return <div className="h-[760px] animate-pulse rounded-lg border border-line bg-panel" aria-busy="true" aria-label="Loading order book theatre" />;
  const o = data.order;
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-3 rounded-lg border border-line bg-panel px-4 py-2.5">
        <button
          onClick={() => { if (t >= n - 1) setT(0); setPlaying((p) => !p); }}
          className="rounded-md bg-accent/15 px-3 py-1 text-xs font-semibold text-accent ring-1 ring-accent/40 hover:bg-accent/25"
        >
          {playing ? "❚❚ Pause" : "▶ Play"}
        </button>
        <label className="flex flex-1 items-center gap-2 text-xs text-muted">
          <span className="sr-only">Playhead</span>
          <input type="range" min={0} max={n - 1} value={t} onChange={(e) => { setPlaying(false); setT(Number(e.target.value)); }} className="w-full accent-cyan-400" aria-label="Playhead position" />
        </label>
        <span className="w-28 text-right font-mono text-xs text-fg">{num(t * stepS, 1)} / {num(n * stepS, 0)} s</span>
        <label className="flex items-center gap-1 text-xs text-muted">
          speed
          <select value={speed} onChange={(e) => setSpeed(Number(e.target.value))} className="rounded border border-line bg-bg px-1 py-0.5 font-mono text-fg">
            {[1, 4, 16, 60].map((s) => <option key={s} value={s}>{s}×</option>)}
          </select>
        </label>
      </div>
      <Panel title="Historical replay · ρ = 0" run={data.historical} heat={view.heat[0]} pLo={view.pLo} pHi={view.pHi} t={t} stepS={stepS} tick={data.tick} showFills={false} badge={<Badge tone="muted">what happened, no order</Badge>} />
      <Panel title="Counterfactual · ρ = 1" run={data.counterfactual} heat={view.heat[1]} pLo={view.pLo} pHi={view.pHi} t={t} stepS={stepS} tick={data.tick} showFills
        badge={<Badge tone="info">VWAP {o.side} {o.size_pct_adv}% ADV · {compact(o.qty_lots, 0)} lots</Badge>} />
      <div className="flex flex-wrap gap-4 text-[11px] text-muted">
        <span><span className="mr-1 inline-block h-2 w-3 rounded-sm bg-[#1ce0d2] align-middle" />bid depth</span>
        <span><span className="mr-1 inline-block h-2 w-3 rounded-sm bg-[#ff5a6e] align-middle" />ask depth (brightness ∝ log size)</span>
        <span><span className="mr-1 inline-block h-2 w-2 rounded-full bg-fg/60 align-middle" />market prints</span>
        <span><span className="mr-1 inline-block h-2 w-2 rotate-45 bg-accent align-middle" />our fills</span>
      </div>
    </div>
  );
}
