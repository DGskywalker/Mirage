"use client";

import { useMemo } from "react";
import { EChart } from "@/components/chart";
import type { J } from "@/lib/data";
import { num } from "@/lib/format";

const SEED_COLORS = ["#22d3ee", "#a78bfa", "#f59e0b", "#34d399", "#f472b6"];

export function TrainingCurves({ seeds, selected }: { seeds: J[]; selected: number }) {
  const opt = useMemo(
    () => ({
      grid: { left: 56, right: 16, top: 34, bottom: 42 },
      legend: { top: 0 },
      tooltip: { trigger: "axis", valueFormatter: (v: number) => num(v) + " bps" },
      xAxis: { type: "value", name: "environment steps", nameLocation: "middle", nameGap: 26 },
      yAxis: { type: "value", name: "episode return (−cost, bps)", nameLocation: "middle", nameGap: 40 },
      series: seeds.map((s, i) => ({
        name: `seed ${s.seed}${s.seed === selected ? " (selected)" : ""}`,
        type: "line",
        showSymbol: false,
        smooth: 0.3,
        lineStyle: { width: s.seed === selected ? 2.2 : 1.2, color: SEED_COLORS[i % 5], opacity: s.seed === selected ? 1 : 0.7 },
        itemStyle: { color: SEED_COLORS[i % 5] },
        data: s.history.map((h: J) => [h.steps, h.mean_return_bps]),
      })),
    }),
    [seeds, selected],
  );
  return <EChart option={opt} height={280} label="PPO training curves per seed" />;
}

export function PairedEpisodes({ rl, twap }: { rl: number[]; twap: number[] }) {
  const opt = useMemo(() => {
    const all = [...rl, ...twap];
    const lo = Math.min(...all), hi = Math.max(...all);
    return {
      grid: { left: 56, right: 16, top: 20, bottom: 42 },
      tooltip: { trigger: "item", formatter: (p: J) => (p.seriesType === "scatter" ? `TWAP ${num(p.data[0])} bps<br/>RL ${num(p.data[1])} bps` : "") },
      xAxis: { type: "value", name: "TWAP cost (bps)", nameLocation: "middle", nameGap: 26, min: Math.floor(lo), max: Math.ceil(hi) },
      yAxis: { type: "value", name: "RL cost (bps)", nameLocation: "middle", nameGap: 40, min: Math.floor(lo), max: Math.ceil(hi) },
      series: [
        { type: "scatter", symbolSize: 7, itemStyle: { color: "#22d3ee", opacity: 0.85 }, data: rl.map((r, i) => [twap[i], r]) },
        { type: "line", showSymbol: false, data: [[lo, lo], [hi, hi]], lineStyle: { color: "#475569", type: "dashed" }, tooltip: { show: false } },
      ],
    };
  }, [rl, twap]);
  return <EChart option={opt} height={280} label="Held-out episodes: RL cost against TWAP cost on the same scenario" />;
}

export function ActionMap({ am }: { am: J }) {
  const opt = useMemo(() => {
    // share of each action per spread bin (summing over imbalance bins)
    const counts: number[][][] = am.counts;
    const bySpread: number[][] = counts.map((rows) => am.actions.map((_: string, a: number) => rows.reduce((s, r) => s + r[a], 0)));
    const tot = bySpread.map((r) => r.reduce((a, b) => a + b, 0) || 1);
    const colors = ["#475569", "#34d399", "#22d3ee", "#f87171", "#059669", "#0891b2", "#b91c1c"];
    return {
      grid: { left: 56, right: 16, top: 50, bottom: 42 },
      legend: { top: 0 },
      tooltip: { trigger: "axis", axisPointer: { type: "shadow" }, valueFormatter: (v: number) => (100 * v).toFixed(1) + "%" },
      xAxis: { type: "category", data: am.spread_bins, name: "spread (ticks)", nameLocation: "middle", nameGap: 26 },
      yAxis: { type: "value", max: 1, axisLabel: { formatter: (v: number) => `${Math.round(100 * v)}%` } },
      series: am.actions.map((a: string, j: number) => ({
        name: a, type: "bar", stack: "a", itemStyle: { color: colors[j % colors.length] },
        data: bySpread.map((r, i) => r[j] / tot[i]),
      })),
    };
  }, [am]);
  return <EChart option={opt} height={300} label="Share of each RL action by spread bucket" />;
}

export function ImbalanceMap({ am }: { am: J }) {
  const opt = useMemo(() => {
    const counts: number[][][] = am.counts;
    // aggressiveness score per (spread, imbalance) cell: 0 passive .. 1 touch .. 2 cross, weighted by frequency
    const aggr = [0, 0, 1, 2, 0, 1, 2];
    const data: J[] = [];
    counts.forEach((rows, i) => rows.forEach((r, j) => {
      const n = r.reduce((a, b) => a + b, 0);
      const trade = r.slice(1).reduce((a, b) => a + b, 0);
      data.push([j, i, n ? r.reduce((s, c, a) => s + c * aggr[a], 0) / Math.max(trade, 1) : null, n]);
    }));
    return {
      grid: { left: 56, right: 70, top: 10, bottom: 50 },
      tooltip: { formatter: (p: J) => (p.data[2] === null ? "no decisions" : `aggressiveness ${num(p.data[2])}<br/>${p.data[3]} decisions`) },
      xAxis: { type: "category", data: am.imbalance_bins, name: "book imbalance (our side)", nameLocation: "middle", nameGap: 30 },
      yAxis: { type: "category", data: am.spread_bins, name: "spread", nameLocation: "middle", nameGap: 36 },
      visualMap: { min: 0, max: 2, right: 0, top: "middle", itemHeight: 120, text: ["cross", "passive"], textStyle: { color: "#94a3b4" }, inRange: { color: ["#065f46", "#0e7490", "#b91c1c"] } },
      series: [{ type: "heatmap", data, label: { show: true, color: "#e6edf3", fontSize: 10, formatter: (p: J) => (p.data[2] === null ? "" : num(p.data[2], 2)) } }],
    };
  }, [am]);
  return <EChart option={opt} height={260} label="RL order aggressiveness by spread and book imbalance" />;
}
