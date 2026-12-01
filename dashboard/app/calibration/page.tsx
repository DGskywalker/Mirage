import type { Metadata } from "next";
import { HawkesQQ, Propagator, VolumeCurve } from "@/components/charts/calibration";
import { Missing, PageHeader } from "@/components/kpi";
import { Synthetic } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { TD, TH, Table } from "@/components/ui/table";
import { load, type J } from "@/lib/data";
import { compact, num } from "@/lib/format";

export const metadata: Metadata = { title: "Calibration", description: "Market parameters, propagator impact kernel, Hawkes order flow and SMM calibration." };

function Rows({ rows }: { rows: [string, React.ReactNode][] }) {
  return (
    <dl className="grid grid-cols-1 gap-x-6 gap-y-1 text-xs sm:grid-cols-2">
      {rows.map(([k, v]) => (
        <div key={k} className="flex justify-between gap-3 border-b border-line/50 py-1">
          <dt className="text-muted">{k}</dt>
          <dd className="font-mono tabular-nums text-fg">{v}</dd>
        </div>
      ))}
    </dl>
  );
}

export default function Calibration() {
  const d = load("calibration");
  if (!d) return <Missing what="calibration" />;
  const c = d.calibration, m = c.market, p = d.propagator, h = d.hawkes, smm = d.smm;
  // log-spaced subsample of the 800-lag kernel keeps the page light
  const n = p?.G?.length ?? 0;
  const idx = [...new Set(Array.from({ length: 80 }, (_, i) => Math.max(1, Math.round(Math.exp((Math.log(n) * i) / 79)))))].filter((x) => x <= n);
  return (
    <>
      <PageHeader title="Calibration">
        Every simulator parameter is estimated from the training days ({c.train_days.join(", ")}) of real {c.symbol} data, then frozen before the
        held-out evaluation. Calibration took {num(c.wall_s, 0)}s.
      </PageHeader>
      <div className="grid gap-4 xl:grid-cols-2">
        <Card>
          <CardHeader><CardTitle>Market</CardTitle></CardHeader>
          <CardContent>
            <Rows rows={[
              ["ADV", `${compact(c.adv.btc, 1)} BTC`],
              ["σ (USD/√s)", num(m.sigma_usd_per_sqrt_s, 3)],
              ["mean spread (ticks)", num(m.spread_mean_ticks, 3)],
              ["P(spread = 1 tick)", num(m.spread_p_one_tick, 3)],
              ["touch depth, median (lots)", num(m.touch_depth_median_lots, 0)],
              ["temp. impact b (USD/BTC²)", num(m.temp_impact_usd_per_btc_per_btc, 4)],
              ["touch refill median (s)", num(m.refill_median_s, 3)],
              ["resilience τ (s)", num(m.resilience_s, 3)],
              ["taker rate (/s)", num(c.rates.taker_per_s, 2)],
              ["limit rate (/s)", num(c.rates.limit_per_s, 1)],
              ["cancel rate (/s)", num(c.rates.cancel_per_s, 1)],
              ["taker size lognormal μ, σ", `${num(c.sizes.mu, 2)}, ${num(c.sizes.sigma, 2)}`],
            ]} />
          </CardContent>
        </Card>
        <Card>
          <CardHeader><div><CardTitle>Intraday volume curve</CardTitle><CardDescription>Training-day volume share per hour, {c.volume_curve.smooth_minutes}-min circular smoothing (drives VWAP).</CardDescription></div></CardHeader>
          <CardContent><VolumeCurve hourly={c.volume_curve.hourly_share} /></CardContent>
        </Card>
        {p ? (
          <Card className="xl:col-span-2">
            <CardHeader><div><CardTitle>Propagator impact kernel</CardTitle><CardDescription>
              Solved from the response function R(ℓ) and sign ACF via the transient-impact identity (NNLS), {compact(p.n_trades, 1)} trades.
              γ = {num(p.gamma_sign_acf, 3)}, fitted β = {num(p.fit.beta, 3)} (no-arbitrage β = (1−γ)/2 = {num(p.beta_theory, 3)}), δ = {num(p.delta, 3)}.
            </CardDescription></div></CardHeader>
            <CardContent><Propagator lags={idx} G={idx.map((i) => p.G[i - 1])} C={idx.map((i) => p.C[i])} fit={p.fit} /></CardContent>
          </Card>
        ) : null}
        {h ? (
          <>
            <Card>
              <CardHeader><div><CardTitle>Hawkes order flow</CardTitle><CardDescription>4-dimensional exponential Hawkes, MLE on {compact(h.n_events, 1)} events.</CardDescription></div></CardHeader>
              <CardContent className="space-y-3">
                <Rows rows={[
                  ["branching ratio", num(h.branching_ratio, 3)],
                  ["log-likelihood", compact(h.loglik, 3)],
                  ["Poisson log-likelihood", compact(h.loglik_poisson, 3)],
                  ["converged", String(h.converged)],
                ]} />
                <Table>
                  <thead><tr><TH>excitation α (row ← col)</TH>{h.names.map((n: string) => <TH key={n} className="text-right">{n}</TH>)}<TH className="text-right">μ</TH></tr></thead>
                  <tbody>
                    {h.names.map((n: string, i: number) => (
                      <tr key={n}><TD className="font-sans text-muted">{n}</TD>{h.alpha[i].map((a: number, j: number) => <TD key={j} className="text-right">{num(a, 3)}</TD>)}<TD className="text-right">{num(h.mu[i], 3)}</TD></tr>
                    ))}
                  </tbody>
                </Table>
              </CardContent>
            </Card>
            <Card>
              <CardHeader><div><CardTitle>Hawkes goodness of fit</CardTitle><CardDescription>Time-rescaled residuals should be Exp(1): solid Hawkes, dotted Poisson.</CardDescription></div></CardHeader>
              <CardContent><HawkesQQ gof={h.gof} /></CardContent>
            </Card>
          </>
        ) : null}
        {smm ? (
          <Card className="xl:col-span-2">
            <CardHeader><div><CardTitle className="flex items-center gap-2">Simulated method of moments <Synthetic /></CardTitle><CardDescription>
              Agent parameters for the fully synthetic mode, {smm.trials} Optuna TPE trials; final distance {num(smm.best_distance, 2)}. Moments of the synthetic market vs the real training data.
            </CardDescription></div></CardHeader>
            <CardContent className="grid gap-6 p-0 md:grid-cols-2">
              <Table>
                <thead><tr><TH>Moment</TH><TH className="text-right">Real</TH><TH className="text-right">Synthetic</TH><TH className="text-right">Ratio</TH></tr></thead>
                <tbody>
                  {Object.keys(smm.real_moments).map((k) => (
                    <tr key={k}><TD className="font-sans text-muted">{k}</TD><TD className="text-right">{num(smm.real_moments[k], 3)}</TD><TD className="text-right">{num(smm.best_moments[k], 3)}</TD><TD className="text-right">{num(smm.best_moments[k] / smm.real_moments[k], 2)}</TD></tr>
                  ))}
                </tbody>
              </Table>
              <Table>
                <thead><tr><TH>Parameter</TH><TH className="text-right">Value</TH></tr></thead>
                <tbody>
                  {Object.entries(smm.best_params).map(([k, v]: [string, J]) => (
                    <tr key={k}><TD className="font-sans text-muted">{k}</TD><TD className="text-right">{typeof v === "number" ? (Math.abs(v) < 0.01 ? v.toExponential(2) : num(v, 3)) : String(v)}</TD></tr>
                  ))}
                </tbody>
              </Table>
            </CardContent>
          </Card>
        ) : null}
      </div>
    </>
  );
}
