"use client";

import { useMemo, useState } from "react";
import { EChart } from "@/components/chart";
import { errorBars } from "@/lib/chart";
import { algoColor, algoLabel, num } from "@/lib/format";
import type { J } from "@/lib/data";

/** The headline: cost(rho=1) - cost(rho=0), paired over identical market scenarios. */
export function MirageGapChart({ gap, height = 300 }: { gap: J[]; height?: number }) {
  const [metric, setMetric] = useState<"cost" | "is">("cost");
  const option = useMemo(() => {
    const key = metric === "cost" ? ["gap_bps", "lo", "hi"] : ["gap_is_bps", "gap_is_lo", "gap_is_hi"];
    const rows = [...gap].sort((a, b) => a[key[0]] - b[key[0]]);
    return {
      grid: { left: 160, right: 24, top: 10, bottom: 36 },
      tooltip: {
        trigger: "item",
        formatter: (p: J) => {
          const r = rows[p.dataIndex];
          return `<b>${algoLabel(r.algo)}</b><br/>gap ${num(r[key[0]])} bps<br/>95% CI [${num(r[key[1]])}, ${num(r[key[2]])}]<br/>${r.n_pairs} paired scenarios`;
        },
      },
      xAxis: { type: "value", name: "bps  (ρ=1 minus ρ=0)", nameLocation: "middle", nameGap: 26 },
      yAxis: { type: "category", data: rows.map((r) => `${algoLabel(r.algo)}  ${r[key[0]] > 0 ? "+" : ""}${num(r[key[0]], 1)}`), axisLabel: { fontSize: 12, fontFamily: "ui-monospace, Menlo, monospace" } },
      series: [
        {
          type: "bar",
          barWidth: "52%",
          data: rows.map((r) => ({ value: r[key[0]], itemStyle: { color: algoColor(r.algo), opacity: 0.85 } })),
          markLine: { silent: true, symbol: "none", data: [{ xAxis: 0 }], lineStyle: { color: "#475569", type: "solid" }, label: { show: false } },
        },
        errorBars(rows.map((r, i) => [i, r[key[1]], r[key[2]]]), true),
      ],
    };
  }, [gap, metric]);
  return (
    <div>
      <div className="mb-2 flex gap-1" role="group" aria-label="Gap metric">
        {(["cost", "is"] as const).map((m) => (
          <button
            key={m}
            onClick={() => setMetric(m)}
            aria-pressed={metric === m}
            className={`rounded px-2 py-1 text-[11px] font-medium ${metric === m ? "bg-accent/15 text-accent" : "text-muted hover:text-fg"}`}
          >
            {m === "cost" ? "Total cost (IS + completion)" : "Perold IS only"}
          </button>
        ))}
      </div>
      <EChart option={option} height={height} label="Mirage gap by algorithm with 95% bootstrap confidence intervals" />
    </div>
  );
}

export function CostVsRho({ table, metric = "cost_mean" }: { table: J[]; metric?: string }) {
  const option = useMemo(() => {
    const algos = [...new Set(table.map((r) => r.algo))] as string[];
    const rhos = [...new Set(table.map((r) => r.rho))].sort() as number[];
    return {
      grid: { left: 48, right: 16, top: 34, bottom: 36 },
      legend: { top: 0, data: algos.map(algoLabel) },
      tooltip: { trigger: "axis", valueFormatter: (v: number) => num(v) + " bps" },
      xAxis: { type: "category", data: rhos.map((r) => `ρ=${r}`), boundaryGap: false },
      yAxis: { type: "value", name: "bps", scale: true },
      series: algos.map((a) => ({
        name: algoLabel(a),
        type: "line",
        symbolSize: 7,
        lineStyle: { width: 2, color: algoColor(a) },
        itemStyle: { color: algoColor(a) },
        data: rhos.map((r) => table.find((t) => t.algo === a && t.rho === r)?.[metric] ?? null),
      })),
    };
  }, [table, metric]);
  return <EChart option={option} height={280} label="Mean execution cost by reactivity rho for each algorithm" />;
}
