"use client";

import { useMemo, useState } from "react";
import { EChart } from "@/components/chart";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { TD, TH, Table } from "@/components/ui/table";
import { errorBars } from "@/lib/chart";
import type { J } from "@/lib/data";
import { algoColor, algoLabel, num, pct, signed } from "@/lib/format";

const COMPONENTS = [
  ["spread_bps", "Spread", "#60a5fa"],
  ["impact_bps", "Impact", "#f87171"],
  ["timing_bps", "Timing", "#a78bfa"],
  ["opportunity_bps", "Opportunity", "#f59e0b"],
  ["fees_bps", "Fees", "#94a3b8"],
  ["completion_bps", "Completion", "#f472b6"],
] as const;

export function TournamentView({ t, box }: { t: J; box: Record<string, J[]> }) {
  const rhos: number[] = t.rhos;
  const [rho, setRho] = useState<number>(rhos[rhos.length - 1]);
  const rows: J[] = useMemo(() => t.table.filter((r: J) => r.rho === rho).sort((a: J, b: J) => a.cost_mean - b.cost_mean), [t, rho]);
  const rankKey = Object.keys(t.ranking).find((k) => Number(k) === rho);
  const rank: J[] = rankKey ? t.ranking[rankKey] : [];
  const algos = rows.map((r) => r.algo);

  const costOpt = useMemo(
    () => ({
      grid: { left: 110, right: 24, top: 10, bottom: 36 },
      tooltip: { trigger: "item", valueFormatter: (v: number) => num(v) + " bps" },
      xAxis: { type: "value", name: "bps", nameLocation: "middle", nameGap: 26 },
      yAxis: { type: "category", data: rows.map((r) => algoLabel(r.algo)), inverse: true },
      series: [
        { type: "bar", barWidth: "50%", data: rows.map((r) => ({ value: r.cost_mean, itemStyle: { color: algoColor(r.algo) } })) },
        errorBars(rows.map((r, i) => [i, r.cost_lo, r.cost_hi]), true),
      ],
    }),
    [rows],
  );

  const tcaOpt = useMemo(
    () => ({
      grid: { left: 110, right: 24, top: 34, bottom: 36 },
      legend: { top: 0 },
      tooltip: { trigger: "axis", axisPointer: { type: "shadow" }, valueFormatter: (v: number) => num(v) + " bps" },
      xAxis: { type: "value", name: "bps", nameLocation: "middle", nameGap: 26 },
      yAxis: { type: "category", data: rows.map((r) => algoLabel(r.algo)), inverse: true },
      series: COMPONENTS.map(([k, name, color]) => ({
        name,
        type: "bar",
        stack: "tca",
        itemStyle: { color },
        data: rows.map((r) => r[k] ?? 0),
      })),
    }),
    [rows],
  );

  const markOpt = useMemo(() => {
    const hs: number[] = t.grid.markout_s;
    return {
      grid: { left: 48, right: 16, top: 34, bottom: 40 },
      legend: { top: 0 },
      tooltip: { trigger: "axis", valueFormatter: (v: number) => num(v) + " bps" },
      xAxis: { type: "category", data: hs.map((h) => `${h}s`), name: "horizon after fill", nameLocation: "middle", nameGap: 26 },
      yAxis: { type: "value", name: "bps", scale: true },
      series: rows.map((r) => ({
        name: algoLabel(r.algo),
        type: "line",
        symbolSize: 6,
        itemStyle: { color: algoColor(r.algo) },
        lineStyle: { color: algoColor(r.algo) },
        data: hs.map((h) => r[`markout_${h}`] ?? null),
      })),
    };
  }, [rows, t]);

  const sizeOpt = useMemo(() => {
    const sizes: number[] = [...new Set<number>(t.by_size.map((r: J) => r.size_pct_adv))].sort((a, b) => a - b);
    return {
      grid: { left: 48, right: 16, top: 34, bottom: 40 },
      legend: { top: 0 },
      tooltip: { trigger: "axis", valueFormatter: (v: number) => num(v) + " bps" },
      xAxis: { type: "category", data: sizes.map((s) => `${s}% ADV`) },
      yAxis: { type: "value", name: "bps" },
      series: algos.map((a) => ({
        name: algoLabel(a),
        type: "bar",
        itemStyle: { color: algoColor(a) },
        data: sizes.map((s) => t.by_size.find((r: J) => r.algo === a && r.rho === rho && r.size_pct_adv === s)?.cost_mean ?? null),
      })),
    };
  }, [t, algos, rho]);

  const boxOpt = useMemo(() => {
    const b = box[String(rho)] ?? [];
    return {
      grid: { left: 110, right: 24, top: 10, bottom: 36 },
      tooltip: {
        trigger: "item",
        formatter: (p: J) => {
          const v = p.data.value ?? p.data;
          return `<b>${p.name}</b><br/>p5 ${num(v[1])} · q1 ${num(v[2])}<br/>median ${num(v[3])}<br/>q3 ${num(v[4])} · p95 ${num(v[5])}`;
        },
      },
      xAxis: { type: "value", name: "bps per run", nameLocation: "middle", nameGap: 26 },
      yAxis: { type: "category", data: b.map((r: J) => algoLabel(r.algo)), inverse: true },
      series: [
        {
          type: "boxplot",
          data: b.map((r: J) => ({ value: r.q, itemStyle: { color: "transparent", borderColor: algoColor(r.algo) } })),
        },
      ],
    };
  }, [box, rho]);

  const pairOpt = useMemo(() => {
    const m = t.pairwise_rho_hi;
    const as: string[] = t.algos;
    const data: J[] = [];
    as.forEach((a, i) => as.forEach((b, j) => data.push([j, i, m[a][b] ? m[a][b].mean : null, m[a][b]?.lo, m[a][b]?.hi])));
    const vals = data.map((d) => d[2]).filter((x) => x !== null) as number[];
    const lim = Math.max(1, ...vals.map(Math.abs));
    return {
      grid: { left: 110, right: 70, top: 10, bottom: 60 },
      tooltip: {
        formatter: (p: J) =>
          p.data[2] === null ? "" : `${algoLabel(as[p.data[1]])} − ${algoLabel(as[p.data[0]])}<br/>${signed(p.data[2])} bps [${num(p.data[3])}, ${num(p.data[4])}]`,
      },
      xAxis: { type: "category", data: as.map(algoLabel), axisLabel: { rotate: 30 } },
      yAxis: { type: "category", data: as.map(algoLabel) },
      visualMap: { min: -lim, max: lim, calculable: false, orient: "vertical", right: 0, top: "middle", itemHeight: 120, inRange: { color: ["#0e7490", "#0e131a", "#b91c1c"] }, textStyle: { color: "#94a3b4" } },
      series: [{ type: "heatmap", data, label: { show: true, color: "#e6edf3", fontSize: 10, formatter: (p: J) => (p.data[2] === null ? "" : signed(p.data[2], 1)) } }],
    };
  }, [t]);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Reactivity">
        <span className="text-xs text-muted">Reactivity</span>
        {rhos.map((r) => (
          <button
            key={r}
            onClick={() => setRho(r)}
            aria-pressed={rho === r}
            className={`rounded-md px-3 py-1 font-mono text-xs ${rho === r ? "bg-accent/15 text-accent ring-1 ring-accent/40" : "bg-panel text-muted ring-1 ring-line hover:text-fg"}`}
          >
            ρ = {r}
          </button>
        ))}
      </div>

      <Card>
        <CardHeader>
          <div>
            <CardTitle>Leaderboard · ρ = {rho}</CardTitle>
            <CardDescription>
              Ranked by mean total cost = Perold implementation shortfall + completion cost of any residual (half spread + calibrated temporary
              impact). Δ vs best is a paired bootstrap 95% CI; ★ marks a significant difference.
            </CardDescription>
          </div>
        </CardHeader>
        <CardContent className="p-0">
          <Table>
            <thead>
              <tr>
                <TH>#</TH><TH>Algo</TH><TH className="text-right">Cost (bps)</TH><TH className="text-right">95% CI</TH>
                <TH className="text-right">Δ vs best</TH><TH className="text-right">IS</TH><TH className="text-right">Completion</TH>
                <TH className="text-right">Impact</TH><TH className="text-right">Fill</TH><TH className="text-right">Passive</TH>
                <TH className="text-right">Particip.</TH><TH className="text-right">σ (risk)</TH>
              </tr>
            </thead>
            <tbody>
              {rows.map((r, i) => {
                const rk = rank.find((x) => x.algo === r.algo);
                return (
                  <tr key={r.algo} className="hover:bg-panel2/60">
                    <TD className="text-muted">{i + 1}</TD>
                    <TD className="font-sans font-medium" style={{ color: algoColor(r.algo) }}>{algoLabel(r.algo)}</TD>
                    <TD className="text-right text-fg">{num(r.cost_mean)}</TD>
                    <TD className="text-right text-muted">[{num(r.cost_lo)}, {num(r.cost_hi)}]</TD>
                    <TD className="text-right">{rk && rk.diff_vs_best !== 0 ? <span>{signed(rk.diff_vs_best)}{rk.significant ? " ★" : ""}</span> : <Badge tone="info">best</Badge>}</TD>
                    <TD className="text-right">{num(r.is_mean)}</TD>
                    <TD className="text-right">{num(r.completion_bps)}</TD>
                    <TD className="text-right">{num(r.impact_bps)}</TD>
                    <TD className="text-right">{pct(r.fill_rate)}</TD>
                    <TD className="text-right">{pct(r.passive_fill_ratio)}</TD>
                    <TD className="text-right">{pct(r.participation)}</TD>
                    <TD className="text-right">{num(r.risk_std_bps)}</TD>
                  </tr>
                );
              })}
            </tbody>
          </Table>
        </CardContent>
      </Card>

      <div className="grid gap-4 xl:grid-cols-2">
        <Card>
          <CardHeader><div><CardTitle>Mean cost with 95% CI</CardTitle><CardDescription>Bootstrap over runs at ρ = {rho}.</CardDescription></div></CardHeader>
          <CardContent><EChart option={costOpt} height={260} label="Mean cost per algorithm with confidence intervals" /></CardContent>
        </Card>
        <Card>
          <CardHeader><div><CardTitle>Cost distribution</CardTitle><CardDescription>Per-run cost: whiskers p5–p95, box interquartile range.</CardDescription></div></CardHeader>
          <CardContent><EChart option={boxOpt} height={260} label="Distribution of per-run cost per algorithm" /></CardContent>
        </Card>
        <Card>
          <CardHeader><div><CardTitle>TCA decomposition</CardTitle><CardDescription>Perold components plus completion cost, mean bps at ρ = {rho}.</CardDescription></div></CardHeader>
          <CardContent><EChart option={tcaOpt} height={280} label="Transaction cost decomposition per algorithm" /></CardContent>
        </Card>
        <Card>
          <CardHeader><div><CardTitle>Cost by order size</CardTitle><CardDescription>Mean total cost per parent size (% of ADV).</CardDescription></div></CardHeader>
          <CardContent><EChart option={sizeOpt} height={280} label="Cost by order size" /></CardContent>
        </Card>
        <Card>
          <CardHeader><div><CardTitle>Fill markouts</CardTitle><CardDescription>Signed mid move after our fills (positive = adverse selection against us).</CardDescription></div></CardHeader>
          <CardContent><EChart option={markOpt} height={260} label="Markouts after fills by horizon" /></CardContent>
        </Card>
        <Card>
          <CardHeader><div><CardTitle>Pairwise differences · ρ = {Math.max(...rhos)}</CardTitle><CardDescription>Row minus column, mean paired cost difference (bps).</CardDescription></div></CardHeader>
          <CardContent><EChart option={pairOpt} height={300} label="Pairwise paired cost differences between algorithms" /></CardContent>
        </Card>
      </div>
    </div>
  );
}
