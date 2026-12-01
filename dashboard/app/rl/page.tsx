import type { Metadata } from "next";
import { ActionMap, ImbalanceMap, PairedEpisodes, TrainingCurves } from "@/components/charts/rl";
import { Kpi, Missing, PageHeader } from "@/components/kpi";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { TD, TH, Table } from "@/components/ui/table";
import { load, type J } from "@/lib/data";
import { algoColor, algoLabel, compact, num, pct, signed } from "@/lib/format";

export const metadata: Metadata = { title: "RL agent", description: "PPO execution agent: training, held-out evaluation against TWAP, and learned policy." };

export default function RL() {
  const r = load("rl");
  if (!r) return <Missing what="RL summary" />;
  const sel = r.seeds.find((s: J) => s.seed === r.selected_seed);
  const d = r.rl_minus_twap_test_bps;
  return (
    <>
      <PageHeader title="Reinforcement-learning execution agent">
        A PPO policy observes book imbalance, spread, queue position, remaining quantity and time left, and chooses a child size × aggressiveness
        (passive / at touch / cross) every {r.ppo ? "decision" : ""} step. Trained on {r.train_days.join(", ")}, selected by validation on training-day
        hours, and evaluated on held-out {r.held_out_days.join(", ")}. Reward is the negative of the same cost metric used in the tournament.
      </PageHeader>
      <div className="mb-5 grid grid-cols-2 gap-3 md:grid-cols-4">
        <Kpi label="RL − TWAP (held-out)" value={`${signed(d.mean)} bps`} sub={`95% CI [${num(d.ci95[0])}, ${num(d.ci95[1])}]`} tone={d.ci95[1] < 0 ? "up" : d.ci95[0] > 0 ? "down" : undefined} />
        <Kpi label="Held-out RL cost" value={`${num(sel?.test_is_bps)} bps`} sub={`TWAP ${num(r.twap_test_is_bps)} bps`} />
        <Kpi label="Seeds trained" value={r.seeds.length} sub={`selected seed ${r.selected_seed}`} />
        <Kpi label="Training steps / seed" value={compact(r.ppo.total_steps, 0)} sub={`${r.n_test_episodes} held-out episodes`} />
      </div>
      <div className="grid gap-4 xl:grid-cols-2">
        <Card><CardHeader><div><CardTitle>Training curves</CardTitle><CardDescription>Mean return of the last 20 episodes. Selection: {r.selection}.</CardDescription></div></CardHeader><CardContent><TrainingCurves seeds={r.seeds} selected={r.selected_seed} /></CardContent></Card>
        <Card><CardHeader><div><CardTitle>Held-out episodes, paired</CardTitle><CardDescription>Each point is one held-out scenario; below the diagonal RL was cheaper.</CardDescription></div></CardHeader><CardContent>{sel ? <PairedEpisodes rl={sel.test_is} twap={r.twap_test_is} /> : null}</CardContent></Card>
        {r.action_map ? (
          <>
            <Card><CardHeader><div><CardTitle>What the policy does</CardTitle><CardDescription>Action shares by spread over {r.action_map.n_decisions.toLocaleString()} held-out decisions.</CardDescription></div></CardHeader><CardContent><ActionMap am={r.action_map} /></CardContent></Card>
            <Card><CardHeader><div><CardTitle>Aggressiveness map</CardTitle><CardDescription>Mean aggressiveness of trading actions (0 passive, 1 touch, 2 cross).</CardDescription></div></CardHeader><CardContent><ImbalanceMap am={r.action_map} /></CardContent></Card>
          </>
        ) : null}
        <Card className="xl:col-span-2">
          <CardHeader><div><CardTitle>In the tournament</CardTitle><CardDescription>RL against TWAP and Almgren–Chriss across ρ (all grid sizes, not just the training size).</CardDescription></div></CardHeader>
          <CardContent className="p-0">
            <Table>
              <thead><tr><TH>Algo</TH><TH>ρ</TH><TH className="text-right">Cost</TH><TH className="text-right">IS</TH><TH className="text-right">Completion</TH><TH className="text-right">Fill</TH><TH className="text-right">Passive</TH><TH className="text-right">Markout 10s</TH></tr></thead>
              <tbody>
                {(r.tournament_rows ?? []).map((t: J) => (
                  <tr key={t.algo + t.rho}>
                    <TD className="font-sans" style={{ color: algoColor(t.algo) }}>{algoLabel(t.algo)}</TD><TD>{t.rho}</TD>
                    <TD className="text-right text-fg">{num(t.cost_mean)}</TD><TD className="text-right">{num(t.is_mean)}</TD><TD className="text-right">{num(t.completion_bps)}</TD>
                    <TD className="text-right">{pct(t.fill_rate)}</TD><TD className="text-right">{pct(t.passive_fill_ratio)}</TD><TD className="text-right">{num(t.markout_10)}</TD>
                  </tr>
                ))}
              </tbody>
            </Table>
          </CardContent>
        </Card>
        <Card className="xl:col-span-2">
          <CardHeader><CardTitle>PPO configuration</CardTitle></CardHeader>
          <CardContent className="grid grid-cols-2 gap-x-6 gap-y-1 font-mono text-xs sm:grid-cols-4">
            {Object.entries(r.ppo).map(([k, v]) => (<div key={k} className="flex justify-between gap-2"><span className="text-muted">{k}</span><span>{String(v)}</span></div>))}
          </CardContent>
        </Card>
      </div>
    </>
  );
}
