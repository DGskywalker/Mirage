import type { Metadata } from "next";
import { DepthProfile } from "@/components/charts/perf";
import { Missing, PageHeader } from "@/components/kpi";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { TD, TH, Table } from "@/components/ui/table";
import { load, type J } from "@/lib/data";
import { compact, num, short } from "@/lib/format";

export const metadata: Metadata = { title: "Data Quality", description: "Provenance, checksums, cleaning and the L2 depth approximation for the Binance data." };

export default function DataQuality() {
  const q = load("data_quality");
  if (!q) return <Missing what="data quality" />;
  const days: string[] = q.days;
  const last = q.per_day[days[days.length - 1]];
  return (
    <>
      <PageHeader title="Data quality" right={<Badge tone={q.ok ? "ok" : "bad"}>{q.ok ? "checks pass" : "checks failed"}</Badge>}>
        Public Binance {q.market} data for <span className="font-mono text-fg">{q.symbol}</span> from data.binance.vision, verified against the published
        SHA-256 checksums, normalised to integer ticks and lots, and cleaned with every quarantined row counted.
      </PageHeader>
      <div className="grid gap-4">
        <Card>
          <CardHeader><CardTitle>Files</CardTitle></CardHeader>
          <CardContent className="p-0">
            <Table>
              <thead><tr><TH>Dataset</TH><TH>Date</TH><TH className="text-right">Size</TH><TH>SHA-256</TH><TH>Checksum</TH></tr></thead>
              <tbody>
                {q.files.map((f: J) => (
                  <tr key={f.dataset + f.date}><TD className="font-sans">{f.dataset}</TD><TD>{f.date}</TD><TD className="text-right">{compact(f.bytes, 1)}B</TD><TD className="text-muted">{short(f.sha256, 16)}…</TD><TD><Badge tone={f.checksum_ok ? "ok" : "bad"}>{f.checksum_ok ? "verified" : "failed"}</Badge></TD></tr>
                ))}
              </tbody>
            </Table>
          </CardContent>
        </Card>
        <Card>
          <CardHeader><div><CardTitle>Cleaning per day</CardTitle><CardDescription>Rows in, rows kept, quarantined by reason; quote gaps over the threshold.</CardDescription></div></CardHeader>
          <CardContent className="p-0">
            <Table>
              <thead><tr>
                <TH>Day</TH><TH className="text-right">Quotes in</TH><TH className="text-right">Quotes kept</TH><TH className="text-right">Quote gaps</TH>
                <TH className="text-right">Trades in</TH><TH className="text-right">Trades kept</TH><TH className="text-right">Wrong-side quarantined</TH>
                <TH className="text-right">Through-touch kept</TH><TH className="text-right">Events</TH><TH className="text-right">Hours</TH>
              </tr></thead>
              <tbody>
                {days.map((d) => {
                  const p = q.per_day[d];
                  return (
                    <tr key={d}>
                      <TD>{d}</TD><TD className="text-right">{p.bookTicker.rows_in.toLocaleString()}</TD><TD className="text-right">{p.bookTicker.rows_clean.toLocaleString()}</TD>
                      <TD className="text-right">{p.bookTicker.gaps.count}</TD><TD className="text-right">{p.aggTrades.rows_in.toLocaleString()}</TD>
                      <TD className="text-right">{p.aggTrades.rows_clean.toLocaleString()}</TD>
                      <TD className="text-right">{p.aggTrades.wrong_side_quarantined.toLocaleString()}</TD><TD className="text-right">{p.aggTrades.through_touch_kept.toLocaleString()}</TD>
                      <TD className="text-right">{compact(p.coverage.events, 2)}</TD><TD className="text-right">{p.coverage.hours_with_quotes}</TD>
                    </tr>
                  );
                })}
              </tbody>
            </Table>
          </CardContent>
        </Card>
        <div className="grid gap-4 xl:grid-cols-2">
          <Card>
            <CardHeader><div><CardTitle className="flex items-center gap-2">L2 approximation <Badge tone="warn">L2-APPROX</Badge></CardTitle><CardDescription>{q.l2_approximation}</CardDescription></div></CardHeader>
            <CardContent className="space-y-1 text-xs text-muted">
              <p>Method: {last.l2.method}.</p>
              <p>{last.l2.levels_per_side} levels per side, re-synthesised from {last.l2.snapshots.toLocaleString()} bookDepth snapshots per day; mean far-field exponent {num(last.l2.far_field_exponent_mean, 3)}.</p>
            </CardContent>
          </Card>
          <Card>
            <CardHeader><div><CardTitle>Near-touch profile</CardTitle><CardDescription>Empirical mean resting lots behind the touch ({days[days.length - 1]}).</CardDescription></div></CardHeader>
            <CardContent><DepthProfile prof={last.l2.near_touch_profile_lots} /></CardContent>
          </Card>
        </div>
      </div>
    </>
  );
}
