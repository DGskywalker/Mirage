"use client";

import { useMemo } from "react";
import { EChart } from "@/components/chart";
import type { J } from "@/lib/data";
import { num } from "@/lib/format";

export function BenchBars({ rows }: { rows: J[] }) {
  const opt = useMemo(() => ({
    grid: { left: 150, right: 70, top: 10, bottom: 36 },
    tooltip: { trigger: "item", formatter: (p: J) => `${p.name}<br/>${num(p.value, 1)} ns/op` },
    xAxis: { type: "log", name: "ns per operation (log)", nameLocation: "middle", nameGap: 26 },
    yAxis: { type: "category", data: rows.map((r) => r.name), inverse: true },
    series: [{ type: "bar", barWidth: "50%", itemStyle: { color: "#22d3ee" }, label: { show: true, position: "right", color: "#e6edf3", fontFamily: "ui-monospace", formatter: (p: J) => num(p.value, 1) }, data: rows.map((r) => r.ns) }],
  }), [rows]);
  return <EChart option={opt} height={Math.max(160, rows.length * 44)} label="C++ microbenchmark latency per operation" />;
}

export function DepthProfile({ prof }: { prof: J }) {
  const opt = useMemo(() => ({
    grid: { left: 56, right: 16, top: 34, bottom: 42 },
    legend: { top: 0 },
    tooltip: { trigger: "axis", valueFormatter: (v: number) => num(v, 1) + " lots" },
    xAxis: { type: "category", data: prof.bid.map((_: number, i: number) => i), name: "ticks behind touch", nameLocation: "middle", nameGap: 26 },
    yAxis: { type: "value", name: "mean lots" },
    series: [
      { name: "bid", type: "bar", itemStyle: { color: "#34d399" }, data: prof.bid },
      { name: "ask", type: "bar", itemStyle: { color: "#f87171" }, data: prof.ask },
    ],
  }), [prof]);
  return <EChart option={opt} height={240} label="Empirical near-touch depth profile" />;
}
