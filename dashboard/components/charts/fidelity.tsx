"use client";

import { useMemo } from "react";
import { EChart } from "@/components/chart";
import type { J } from "@/lib/data";
import { num } from "@/lib/format";

const C = { real: "#e6edf3", sim: "#22d3ee", synthetic: "#fbbf24" };
const NAMES = { real: "Real (held-out)", sim: "Hybrid sim", synthetic: "Synthetic (SYNTHETIC)" };
type K = keyof typeof C;

function seriesSet(series: J, pick: (s: J) => [number, number][], kinds: K[] = ["real", "sim", "synthetic"]) {
  return kinds
    .filter((k) => series[k])
    .map((k) => ({
      name: NAMES[k],
      type: "line",
      showSymbol: false,
      lineStyle: { width: k === "real" ? 2.2 : 1.6, color: C[k], type: k === "synthetic" ? "dashed" : "solid" },
      itemStyle: { color: C[k] },
      data: pick(series[k]),
    }));
}

const base = (x: J, y: J) => ({
  grid: { left: 56, right: 16, top: 34, bottom: 42 },
  legend: { top: 0 },
  tooltip: { trigger: "axis", valueFormatter: (v: number) => num(v, 4) },
  xAxis: { nameLocation: "middle", nameGap: 26, ...x },
  yAxis: { nameLocation: "middle", nameGap: 40, ...y },
});

export function QQ({ series }: { series: J }) {
  const opt = useMemo(() => {
    const real: number[] = series.real.return_quantiles;
    const lim = Math.max(...real.map(Math.abs));
    const s = (["sim", "synthetic"] as K[]).filter((k) => series[k]).map((k) => ({
      name: NAMES[k], type: "scatter", symbolSize: 4, itemStyle: { color: C[k] },
      data: (series[k].return_quantiles as number[]).map((q, i) => [real[i], q]),
    }));
    return {
      ...base({ type: "value", name: "real 1-min return quantile", min: -lim, max: lim }, { type: "value", name: "model quantile" }),
      tooltip: { trigger: "item" },
      series: [...s, { type: "line", name: "y = x", showSymbol: false, data: [[-lim, -lim], [lim, lim]], lineStyle: { color: "#475569", type: "dashed" } }],
    };
  }, [series]);
  return <EChart option={opt} height={280} label="Quantile-quantile plot of one-minute returns, model vs real" />;
}

export function AbsAcf({ series }: { series: J }) {
  const opt = useMemo(
    () => ({ ...base({ type: "log", name: "lag (minutes)" }, { type: "value", name: "ACF of |r|" }), series: seriesSet(series, (s) => (s.abs_acf as number[]).map((v, i) => [i + 1, v])) }),
    [series],
  );
  return <EChart option={opt} height={260} label="Autocorrelation of absolute returns (volatility clustering)" />;
}

export function SignAcf({ series }: { series: J }) {
  const opt = useMemo(
    () => ({
      ...base({ type: "log", name: "lag (trades)" }, { type: "log", name: "trade-sign ACF" }),
      series: seriesSet(series, (s) => (s.sign_acf as number[]).map((v, i) => [i + 1, v > 0 ? v : null] as [number, number])),
    }),
    [series],
  );
  return <EChart option={opt} height={260} label="Trade sign autocorrelation on log-log axes (long memory)" />;
}

export function Seasonality({ series }: { series: J }) {
  const opt = useMemo(() => {
    const norm = (v: number[]) => { const m = v.reduce((a, b) => a + b, 0) / v.length; return v.map((x) => x / m); };
    return {
      ...base({ type: "category", name: "hour (UTC)", data: Array.from({ length: 24 }, (_, i) => i) }, { type: "value", name: "relative to daily mean" }),
      series: [
        ...seriesSet(series, (s) => norm(s.hourly_volume).map((v, i) => [i, v]), ["real", "sim"]).map((x) => ({ ...x, name: x.name + " volume" })),
        ...seriesSet(series, (s) => norm(s.hourly_sigma).map((v, i) => [i, v]), ["real", "sim"]).map((x) => ({ ...x, name: x.name + " σ", lineStyle: { ...x.lineStyle, type: "dotted" } })),
      ],
    };
  }, [series]);
  return <EChart option={opt} height={260} label="Intraday seasonality of volume and volatility" />;
}

export function Hist({ fact, name, unit }: { fact: J; name: string; unit: string }) {
  const opt = useMemo(() => {
    const e: number[] = fact.hist_edges;
    const mids = e.slice(0, -1).map((x, i) => (x + e[i + 1]) / 2);
    return {
      ...base({ type: "value", name: unit, min: e[0], max: e[e.length - 1] }, { type: "value", name: "density" }),
      series: [
        { name: "Real (held-out)", type: "line", step: "middle", showSymbol: false, lineStyle: { color: C.real, width: 2 }, itemStyle: { color: C.real }, data: mids.map((m, i) => [m, fact.real_hist[i]]) },
        { name: "Hybrid sim", type: "line", step: "middle", showSymbol: false, areaStyle: { color: "rgba(34,211,238,0.15)" }, lineStyle: { color: C.sim }, itemStyle: { color: C.sim }, data: mids.map((m, i) => [m, fact.sim_hist[i]]) },
      ],
    };
  }, [fact, unit]);
  return <EChart option={opt} height={240} label={`${name} distribution, simulated vs real`} />;
}

export function SqrtImpact({ fact }: { fact: J }) {
  const opt = useMemo(() => {
    const pts: J[] = fact.points;
    const x0 = pts[0].pct_adv, y0 = pts[0].impact_bps;
    const xs = [x0, pts[pts.length - 1].pct_adv];
    return {
      ...base({ type: "log", name: "metaorder size (% ADV)" }, { type: "log", name: "impact (bps)" }),
      tooltip: { trigger: "item" },
      series: [
        { name: "Simulated metaorders", type: "scatter", symbolSize: 9, itemStyle: { color: C.sim }, data: pts.map((p) => [p.pct_adv, p.impact_bps]) },
        { name: "√ law (slope ½)", type: "line", showSymbol: false, lineStyle: { color: "#475569", type: "dashed" }, data: xs.map((x) => [x, y0 * Math.sqrt(x / x0)]) },
        { name: `fitted slope ${num(fact.exponent, 2)}`, type: "line", showSymbol: false, lineStyle: { color: "#f472b6" }, data: xs.map((x) => [x, y0 * Math.pow(x / x0, fact.exponent)]) },
      ],
    };
  }, [fact]);
  return <EChart option={opt} height={260} label="Metaorder impact versus size on log-log axes" />;
}
