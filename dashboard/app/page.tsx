import Link from "next/link";
import { CostVsRho, MirageGapChart } from "@/components/charts/gap";
import { Kpi, Missing, PageHeader } from "@/components/kpi";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { load } from "@/lib/data";
import { algoLabel, compact, num, short, signed } from "@/lib/format";

export default function Overview() {
  const ov = load("overview");
  const tour = load("tournament");
  const cal = load("calibration");
  const k = ov?.kpi ?? {};
  const det = k.determinism ?? {};
  const twap = ov?.mirage_gap?.find((g: { algo: string }) => g.algo === "twap");
  return (
    <>
      <PageHeader
        title="Does your backtest believe in a mirage?"
        right={k.stamp ? <Badge tone={k.stamp === "CERTIFIED" ? "ok" : "warn"}>{k.stamp}</Badge> : null}
      >
        Mirage replays real Binance BTCUSDT order flow and lets the market <em>react</em> to your order. ρ = 0 is a classic
        non-reactive replay; ρ = 1 adds the full calibrated reaction (propagator impact, queue refill, reactive agents). The{" "}
        <span className="text-accent">mirage gap</span> is the extra cost the replay never sees: cost at ρ = 1 minus cost at ρ = 0,
        paired on identical held-out market scenarios.
      </PageHeader>

      <div className="mb-5 grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        <Kpi label="Fidelity" value={k.fidelity_total ? `${k.fidelity_pass}/${k.fidelity_total}` : "—"} sub={k.certified ? "critical facts pass · certified" : "not certified"} tone={k.certified ? "up" : "down"} />
        <Kpi label="TWAP mirage gap" value={twap ? `${signed(twap.gap_bps, 1)} bps` : "—"} sub={twap ? `95% CI [${num(twap.lo, 1)}, ${num(twap.hi, 1)}]` : undefined} tone="accent" />
        <Kpi label={`Best algo at ρ=${k.best_algo_rho ?? 1}`} value={k.best_algo ? algoLabel(k.best_algo) : "—"} sub="lowest mean cost · mostly passive (see caveats)" />
        <Kpi label="Tournament runs" value={k.n_runs ? compact(k.n_runs, 0) : "—"} sub={tour ? `${tour.held_out_days?.length} held-out day(s)` : undefined} />
        <Kpi label="Replay speed" value={k.events_per_s ? `${compact(k.events_per_s, 2)}/s` : "—"} sub="events, ρ=1, single core" />
        <Kpi label="Determinism" value={det.checked ? `${det.matched}/${det.checked}` : "—"} sub="runs replayed bit-for-bit" tone={det.checked && det.matched === det.checked ? "up" : undefined} />
      </div>

      {ov?.mirage_gap ? (
        <div className="grid gap-4 xl:grid-cols-5">
          <Card className="xl:col-span-3">
            <CardHeader>
              <div>
                <CardTitle>The mirage gap</CardTitle>
                <CardDescription>
                  Paired difference per algo, mean with 95% bootstrap CI. Positive means the non-reactive replay understates cost.
                </CardDescription>
              </div>
            </CardHeader>
            <CardContent>
              <MirageGapChart gap={ov.mirage_gap} />
            </CardContent>
          </Card>
          <Card className="xl:col-span-2">
            <CardHeader>
              <div>
                <CardTitle>Cost vs reactivity</CardTitle>
                <CardDescription>Mean total cost (Perold IS + completion of any residual) at each ρ.</CardDescription>
              </div>
            </CardHeader>
            <CardContent>{tour ? <CostVsRho table={tour.table} /> : null}</CardContent>
          </Card>
        </div>
      ) : (
        <Missing what="tournament" />
      )}

      <div className="mt-4 grid gap-4 md:grid-cols-3">
        <Card>
          <CardHeader><CardTitle>Data</CardTitle></CardHeader>
          <CardContent className="space-y-1 text-xs text-muted">
            <p>
              Real Binance USD-M futures <span className="font-mono text-fg">{cal?.calibration?.symbol ?? "BTCUSDT"}</span> (bookTicker,
              aggTrades, bookDepth). Calibrated on <span className="font-mono text-fg">{cal?.calibration?.train_days?.join(", ")}</span>; every
              tournament number is on held-out <span className="font-mono text-fg">{tour?.held_out_days?.join(", ")}</span>.
            </p>
            <p>Deeper book levels are approximated (L2-APPROX). See <Link className="text-accent underline underline-offset-2" href="/data-quality/">Data Quality</Link>.</p>
          </CardContent>
        </Card>
        <Card>
          <CardHeader><CardTitle>Gate</CardTitle></CardHeader>
          <CardContent className="space-y-1 text-xs text-muted">
            <p>
              The tournament only runs once the simulator passes its pre-registered fidelity report card on held-out data. Forcing it
              anyway stamps every result UNCERTIFIED.
            </p>
            <p><Link className="text-accent underline underline-offset-2" href="/fidelity/">Open the report card →</Link></p>
          </CardContent>
        </Card>
        <Card>
          <CardHeader><CardTitle>Reproduce</CardTitle></CardHeader>
          <CardContent className="space-y-2 text-xs text-muted">
            <pre className="overflow-x-auto rounded bg-bg p-2 font-mono text-[11px] text-fg">make all PROFILE=small{"\n"}mirage replay &lt;run_id&gt;</pre>
            <p>Built from commit <span className="font-mono text-fg">{short(k.git_sha, 10)}</span>, profile <span className="font-mono text-fg">{k.profile}</span>.</p>
          </CardContent>
        </Card>
      </div>
    </>
  );
}
