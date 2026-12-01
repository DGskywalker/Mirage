"use client";

import { useMemo } from "react";
import { EChart } from "@/components/chart";
import type { J } from "@/lib/data";
import { num } from "@/lib/format";

export function Propagator({ lags, G, C, fit }: { lags: number[]; G: number[]; C: number[]; fit: J }) {
  const opt = useMemo(() => ({
    grid: { left: 56, right: 56, top: 34, bottom: 42 },
    legend: { top: 0 },
    tooltip: { trigger: "axis", valueFormatter: (v: number) => num(v, 4) },
    xAxis: { type: "log", name: "lag ℓ (trades)", nameLocation: "middle", nameGap: 26 },
    yAxis: [
      { type: "value", name: "G(ℓ) ticks", nameLocation: "middle", nameGap: 40 },
      { type: "log", name: "sign ACF C(ℓ)", nameLocation: "middle", nameGap: 40, splitLine: { show: false } },
    ],
    series: [
      { name: "G(ℓ) empirical", type: "line", showSymbol: false, lineStyle: { color: "#22d3ee", width: 2 }, itemStyle: { color: "#22d3ee" }, data: lags.map((l, i) => [l, G[i]]) },
      { name: `fit g0(1+ℓ/ℓ0)^−β, β=${num(fit.beta, 2)}`, type: "line", showSymbol: false, lineStyle: { color: "#f472b6", type: "dashed" }, itemStyle: { color: "#f472b6" },
        data: lags.filter((l) => l >= fit.peak_lag).map((l) => [l, fit.g0_ticks * Math.pow(1 + l / fit.tau0_trades, -fit.beta)]) },
      { name: "C(ℓ)", type: "line", yAxisIndex: 1, showSymbol: false, lineStyle: { color: "#fbbf24", width: 1.4 }, itemStyle: { color: "#fbbf24" }, data: lags.map((l, i) => [l, C[i] > 0 ? C[i] : null]) },
    ],
  }), [lags, G, C, fit]);
  return <EChart option={opt} height={300} label="Propagator kernel and trade sign autocorrelation" />;
}

export function HawkesQQ({ gof }: { gof: J }) {
  const opt = useMemo(() => {
    const p: number[] = gof.exp_quantiles;
    const dims = Object.keys(gof.dims);
    const colors = ["#22d3ee", "#a78bfa", "#34d399", "#f59e0b"];
    const lim = 5;
    return {
      grid: { left: 56, right: 16, top: 50, bottom: 42 },
      legend: { top: 0 },
      tooltip: { trigger: "item" },
      xAxis: { type: "value", name: "Exp(1) quantile", nameLocation: "middle", nameGap: 26, max: lim },
      yAxis: { type: "value", name: "residual quantile", nameLocation: "middle", nameGap: 40, max: lim },
      series: [
        ...dims.map((d, i) => ({ name: `${d} (Hawkes)`, type: "line", showSymbol: false, lineStyle: { color: colors[i] }, itemStyle: { color: colors[i] }, data: p.map((q, j) => [q, gof.dims[d].qq_hawkes[j]]) })),
        ...dims.map((d, i) => ({ name: `${d} (Poisson)`, type: "line", showSymbol: false, lineStyle: { color: colors[i], type: "dotted", opacity: 0.6 }, itemStyle: { color: colors[i] }, data: p.map((q, j) => [q, gof.dims[d].qq_poisson[j]]) })),
        { type: "line", showSymbol: false, data: [[0, 0], [lim, lim]], lineStyle: { color: "#475569", type: "dashed" }, tooltip: { show: false } },
      ],
    };
  }, [gof]);
  return <EChart option={opt} height={320} label="Hawkes compensator residual QQ plot against exponential" />;
}

export function VolumeCurve({ hourly }: { hourly: number[] }) {
  const opt = useMemo(() => ({
    grid: { left: 48, right: 16, top: 16, bottom: 42 },
    tooltip: { trigger: "axis", valueFormatter: (v: number) => (100 * v).toFixed(2) + "%" },
    xAxis: { type: "category", data: hourly.map((_, i) => i), name: "hour (UTC)", nameLocation: "middle", nameGap: 26 },
    yAxis: { type: "value", axisLabel: { formatter: (v: number) => (100 * v).toFixed(0) + "%" } },
    series: [{ type: "bar", itemStyle: { color: "#22d3ee", opacity: 0.8 }, data: hourly }],
  }), [hourly]);
  return <EChart option={opt} height={220} label="Intraday volume curve by hour" />;
}
