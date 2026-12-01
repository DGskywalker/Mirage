import type { Metadata } from "next";
import { BenchBars } from "@/components/charts/perf";
import { Kpi, Missing, PageHeader } from "@/components/kpi";
import { Badge, Synthetic } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { TD, TH, Table } from "@/components/ui/table";
import { load, type J } from "@/lib/data";
import { compact, num, short } from "@/lib/format";

export const metadata: Metadata = { title: "Performance & Determinism", description: "C++ benchmarks, replay throughput, bit-for-bit determinism checks, coverage and fuzzing." };

const toNs = (b: J) => b.real_time * ({ ns: 1, us: 1e3, ms: 1e6, s: 1e9 } as Record<string, number>)[b.time_unit];

export default function Performance() {
  const b = load("bench");
  const ov = load("overview");
  const q = load("quality");
  const t = load("tournament");
  if (!b) return <Missing what="benchmark" />;
  const micro = b.cpp.benchmarks.filter((x: J) => toNs(x) < 1e5).map((x: J) => ({ name: x.name.replace("BM_", ""), ns: toNs(x) }));
  const macro = b.cpp.benchmarks.filter((x: J) => toNs(x) >= 1e5);
  const det = ov?.kpi?.determinism;
  const r0 = b.replay_real_data["rho_0.0"], r1 = b.replay_real_data["rho_1.0"];
  return (
    <>
      <PageHeader title="Performance & determinism">
        Built {b.build.build_type} with {b.build.compiler} (C++{b.build.cxx_standard}) on {b.machine.cpu}, {b.machine.cpu_count} cores, {num(b.machine.memory_gb, 0)} GB.
      </PageHeader>
      <div className="mb-5 grid grid-cols-2 gap-3 md:grid-cols-4">
        <Kpi label="Replay, ρ = 0" value={`${compact(r0.events_per_s, 2)}/s`} sub={`${compact(r0.events, 1)} real events`} tone="accent" />
        <Kpi label="Replay, ρ = 1" value={`${compact(r1.events_per_s, 2)}/s`} sub="with reactive agents + impact" tone="accent" />
        <Kpi label="Determinism" value={det?.checked ? `${det.matched}/${det.checked}` : "—"} sub="sampled runs, bit-for-bit" tone={det?.checked && det.matched === det.checked ? "up" : "down"} />
        <Kpi label="Tournament throughput" value={t?.events_per_s_per_core ? `${compact(t.events_per_s_per_core, 2)}/s` : "—"} sub={t?.workers ? `per core, ${t.workers} workers` : undefined} />
      </div>
      <div className="grid gap-4 xl:grid-cols-2">
        <Card>
          <CardHeader><div><CardTitle className="flex items-center gap-2">Microbenchmarks <Synthetic /></CardTitle><CardDescription>Google Benchmark on generated order streams ({b.cpp.label}).</CardDescription></div></CardHeader>
          <CardContent><BenchBars rows={micro} /></CardContent>
        </Card>
        <Card>
          <CardHeader><div><CardTitle>Replay on real data</CardTitle><CardDescription>{b.replay_real_data.note ?? `${b.replay_real_data.date}`}</CardDescription></div></CardHeader>
          <CardContent className="p-0">
            <Table>
              <thead><tr><TH>Mode</TH><TH className="text-right">Events</TH><TH className="text-right">Wall (s)</TH><TH className="text-right">Events/s</TH></tr></thead>
              <tbody>
                {(["rho_0.0", "rho_1.0"] as const).map((k) => (
                  <tr key={k}><TD>{k.replace("rho_", "ρ = ")}</TD><TD className="text-right">{b.replay_real_data[k].events.toLocaleString()}</TD><TD className="text-right">{num(b.replay_real_data[k].wall_s, 2)}</TD><TD className="text-right">{compact(b.replay_real_data[k].events_per_s, 2)}</TD></tr>
                ))}
                {macro.map((x: J) => (
                  <tr key={x.name}><TD>{x.name.replace("BM_", "")} <span className="text-warn">(synthetic)</span></TD><TD className="text-right">—</TD><TD className="text-right">{num(toNs(x) / 1e9, 3)}</TD><TD className="text-right">—</TD></tr>
                ))}
              </tbody>
            </Table>
          </CardContent>
        </Card>
        <Card className="xl:col-span-2">
          <CardHeader><div><CardTitle>Determinism: replayed runs</CardTitle><CardDescription>
            Each run is re-simulated from its manifest (config, calibration, data, code and seed hashes) and its BLAKE3 event-log hashes compared. Reproduce one with <code className="font-mono">mirage replay &lt;run_id&gt;</code>.
          </CardDescription></div></CardHeader>
          <CardContent className="p-0">
            <Table>
              <thead><tr><TH>Run id</TH><TH>Full event-log hash</TH><TH>Market hash</TH><TH>Result</TH></tr></thead>
              <tbody>
                {(det?.runs ?? []).map((r: J) => (
                  <tr key={r.run_id}><TD>{short(r.run_id, 12)}</TD><TD className="text-muted">{short(r.replayed.full_hash, 24)}</TD><TD className="text-muted">{short(r.replayed.market_hash, 24)}</TD><TD><Badge tone={r.match ? "ok" : "bad"}>{r.match ? "match" : "mismatch"}</Badge></TD></tr>
                ))}
              </tbody>
            </Table>
          </CardContent>
        </Card>
        {q ? (
          <Card className="xl:col-span-2">
            <CardHeader><CardTitle>Test quality</CardTitle></CardHeader>
            <CardContent className="grid grid-cols-2 gap-3 md:grid-cols-4">
              <Kpi label="Python coverage" value={q.coverage?.python_percent !== undefined ? `${num(q.coverage.python_percent, 1)}%` : "—"} sub="pytest-cov, gate ≥ 85%" />
              <Kpi label="C++ line coverage" value={q.coverage?.cpp_line_percent !== undefined ? `${num(q.coverage.cpp_line_percent, 1)}%` : "—"} sub="llvm-cov, gate ≥ 80%" />
              <Kpi label="Fuzzing" value={q.fuzz ? `${compact(q.fuzz.runs, 2)} execs` : "—"} sub={q.fuzz ? `${q.fuzz.seconds}s libFuzzer + ASan/UBSan, ${q.fuzz.crashed ? "CRASH" : "no crashes"}` : undefined} tone={q.fuzz && !q.fuzz.crashed ? "up" : undefined} />
              <Kpi label="Fuzz speed" value={q.fuzz ? `${compact(q.fuzz.execs_per_sec, 1)}/s` : "—"} sub="matching-engine invariants" />
            </CardContent>
          </Card>
        ) : null}
      </div>
    </>
  );
}
