import type { Metadata } from "next";
import { Missing, PageHeader } from "@/components/kpi";
import { TournamentView } from "@/components/charts/tournament";
import { Badge } from "@/components/ui/badge";
import { load, type J } from "@/lib/data";

export const metadata: Metadata = { title: "Tournament", description: "Execution algorithm tournament on held-out days: leaderboard, TCA, markouts and paired bootstrap statistics." };

function quantile(s: number[], q: number) {
  const p = (s.length - 1) * q, i = Math.floor(p), f = p - i;
  return i + 1 < s.length ? s[i] * (1 - f) + s[i + 1] * f : s[i];
}

export default function Tournament() {
  const t = load("tournament");
  const runs: J[] | null = load("runs_sample");
  if (!t) return <Missing what="tournament" />;
  // per-run cost distribution summarised at build time (keeps the page light)
  const box: Record<string, J[]> = {};
  for (const r of t.rhos) {
    box[String(r)] = t.algos.map((a: string) => {
      const v = (runs ?? []).filter((x) => x.algo === a && x.rho === r).map((x) => x.cost_bps).filter((x) => x !== null).sort((x, y) => x - y);
      return { algo: a, q: v.length ? [0.05, 0.25, 0.5, 0.75, 0.95].map((q) => quantile(v, q)) : [0, 0, 0, 0, 0] };
    });
  }
  const g = t.grid;
  return (
    <>
      <PageHeader title="Execution tournament" right={<Badge tone={t.stamp === "CERTIFIED" ? "ok" : "warn"}>{t.stamp}</Badge>}>
        Every algorithm trades the same {t.n_runs.toLocaleString()} scenarios on held-out day(s) {t.held_out_days.join(", ")}: sizes{" "}
        {g.sizes_pct_adv.join(" / ")}% of ADV × {g.sides.join(" & ")} × start hours {g.start_hours_utc.join(", ")} UTC × ρ ∈ {"{"}
        {g.rhos.join(", ")}
        {"}"} × {g.seeds} seeds, over a {g.horizon_minutes}-minute horizon with {g.decision_s}s decisions.
      </PageHeader>
      <div className="mb-4 rounded-lg border border-warn/30 bg-warn/5 px-4 py-3 text-xs leading-relaxed text-muted">
        <span className="font-semibold text-warn">Read with care.</span> (1) Propagator impact is driven only by our <em>aggressive</em> child
        orders; passive fills move no price, so passive-heavy strategies (the RL policy posts almost everything) show little reaction cost. (2) At
        ρ = 0 passive orders fill through a shadow queue model; at ρ &gt; 0 they are matched in the book. Part of the ρ = 1 − ρ = 0 gap therefore comes
        from the fill model, not from the market reacting. (3) POV at its fixed rate cannot finish the larger parents; its cost is dominated by the
        completion charge.
      </div>
      <TournamentView t={t} box={box} />
    </>
  );
}
