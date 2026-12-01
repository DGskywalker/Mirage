import type { Metadata } from "next";
import { AbsAcf, Hist, QQ, Seasonality, SignAcf, SqrtImpact } from "@/components/charts/fidelity";
import { Missing, PageHeader } from "@/components/kpi";
import { Badge, Synthetic } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { TD, TH, Table } from "@/components/ui/table";
import { load, type J } from "@/lib/data";
import { num } from "@/lib/format";

export const metadata: Metadata = { title: "Fidelity", description: "Pre-registered stylized-fact report card that gates the tournament." };

const LABEL: Record<string, string> = {
  fat_tails: "Fat tails of returns",
  no_linear_acf: "No linear return autocorrelation",
  vol_clustering: "Volatility clustering",
  sign_long_memory: "Long memory of trade signs",
  spread: "Spread distribution",
  depth: "Touch depth distribution",
  seasonality: "Intraday seasonality",
  sqrt_impact: "Square-root impact law",
};

function detail(k: string, f: J): string {
  switch (k) {
    case "fat_tails": return `kurtosis real ${num(f.real_kurtosis, 1)} · sim ${num(f.sim_kurtosis, 1)}; Hill α ${num(f.real_hill, 2)} / ${num(f.sim_hill, 2)}`;
    case "no_linear_acf": return `mean |ACF| real ${num(f.real, 3)} · sim ${num(f.sim, 3)}`;
    case "vol_clustering": return `|r| ACF (${f.lags} lags) real ${num(f.real, 3)} · sim ${num(f.sim, 3)}`;
    case "sign_long_memory": return `decay γ real ${num(f.real_gamma, 2)} · sim ${num(f.sim_gamma, 2)}`;
    case "spread": return `mean real ${num(f.real_mean, 2)} · sim ${num(f.sim_mean, 2)} ticks; W1 ${num(f.w1_ticks, 2)}`;
    case "depth": return `mean real ${num(f.real_mean, 0)} · sim ${num(f.sim_mean, 0)} lots; rel. W1 ${num(f.w1_rel, 2)}`;
    case "seasonality": return `corr volume ${num(f.corr_volume, 2)} · σ ${num(f.corr_sigma, 2)}`;
    case "sqrt_impact": return `fitted exponent ${num(f.exponent, 2)} (√-law: 0.5)`;
    default: return "";
  }
}

function CardTable({ card }: { card: J }) {
  return (
    <Table>
      <thead><tr><TH>Stylized fact</TH><TH>Critical</TH><TH>Status</TH><TH>Evidence</TH></tr></thead>
      <tbody>
        {Object.entries(card).map(([k, f]: [string, J]) => (
          <tr key={k}>
            <TD className="font-sans text-fg">{LABEL[k] ?? k}</TD>
            <TD>{f.critical ? <Badge tone="info">critical</Badge> : <span className="text-muted">—</span>}</TD>
            <TD><Badge tone={f.status === "pass" ? "ok" : f.critical ? "bad" : "warn"}>{f.status}</Badge></TD>
            <TD className="text-muted">{detail(k, f)}</TD>
          </tr>
        ))}
      </tbody>
    </Table>
  );
}

export default function Fidelity() {
  const f = load("fidelity");
  if (!f) return <Missing what="fidelity report" />;
  const s = f.series;
  return (
    <>
      <PageHeader title="Fidelity report card" right={<Badge tone={f.certified ? "ok" : "bad"}>{f.certified ? "CERTIFIED" : "NOT CERTIFIED"}</Badge>}>
        The hybrid simulator is replayed on held-out day(s) {f.held_out_days.join(", ")} and graded against the real market on eight stylized
        facts with thresholds pre-registered in <code className="font-mono">docs/design/08</code> before any result was seen. All critical facts must pass for the
        tournament to run without the UNCERTIFIED stamp.
      </PageHeader>
      <div className="grid gap-4 xl:grid-cols-2">
        <Card className="xl:col-span-2">
          <CardHeader><div><CardTitle>Hybrid mode · real order flow + reactive agents</CardTitle><CardDescription>Simulated vs real on held-out data.</CardDescription></div></CardHeader>
          <CardContent className="p-0"><CardTable card={f.card} /></CardContent>
        </Card>
        {s.real?.hourly_volume && s.sim?.hourly_volume ? (
          <Card className="xl:col-span-2">
            <CardHeader><div><CardTitle className="flex items-center gap-2">Diagnostic: traded volume <Badge tone="muted">ungraded</Badge></CardTitle><CardDescription>
              Not pre-registered, so it never gates. Total traded volume of the hybrid market (no order of ours) relative to the real held-out tape.
            </CardDescription></div></CardHeader>
            <CardContent className="font-mono text-sm">
              hybrid / real volume = {num(s.sim.hourly_volume.reduce((a: number, b: number) => a + b, 0) / s.real.hourly_volume.reduce((a: number, b: number) => a + b, 0), 3)}
            </CardContent>
          </Card>
        ) : null}
        <Card><CardHeader><div><CardTitle>Return distribution (QQ)</CardTitle><CardDescription>1-minute log returns.</CardDescription></div></CardHeader><CardContent><QQ series={s} /></CardContent></Card>
        <Card><CardHeader><div><CardTitle>Volatility clustering</CardTitle><CardDescription>Autocorrelation of |returns|.</CardDescription></div></CardHeader><CardContent><AbsAcf series={s} /></CardContent></Card>
        <Card><CardHeader><div><CardTitle>Trade-sign long memory</CardTitle><CardDescription>Power-law decay of the sign ACF.</CardDescription></div></CardHeader><CardContent><SignAcf series={s} /></CardContent></Card>
        <Card><CardHeader><div><CardTitle>Seasonality</CardTitle><CardDescription>Hourly volume and volatility profiles.</CardDescription></div></CardHeader><CardContent><Seasonality series={s} /></CardContent></Card>
        <Card><CardHeader><div><CardTitle>Spread</CardTitle></div></CardHeader><CardContent><Hist fact={f.card.spread} name="Spread" unit="ticks" /></CardContent></Card>
        <Card><CardHeader><div><CardTitle>Touch depth</CardTitle></div></CardHeader><CardContent><Hist fact={f.card.depth} name="Touch depth" unit="log lots" /></CardContent></Card>
        <Card className="xl:col-span-2">
          <CardHeader><div><CardTitle>Square-root impact</CardTitle><CardDescription>TWAP metaorders vs a no-trade twin run, same seed. Non-critical fact.</CardDescription></div></CardHeader>
          <CardContent><SqrtImpact fact={f.card.sqrt_impact} /></CardContent>
        </Card>
        {f.synthetic_card ? (
          <Card className="xl:col-span-2">
            <CardHeader>
              <div>
                <CardTitle className="flex items-center gap-2">Synthetic mode <Synthetic /></CardTitle>
                <CardDescription>
                  Fully agent-generated market (no real order flow), calibrated by simulated method of moments. Shown for transparency; it does
                  not gate the tournament.
                </CardDescription>
              </div>
            </CardHeader>
            <CardContent className="p-0"><CardTable card={f.synthetic_card} /></CardContent>
          </Card>
        ) : null}
      </div>
    </>
  );
}
