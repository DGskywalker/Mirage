import { cn, keepRho } from "@/lib/utils";

export function Kpi({ label, value, sub, tone }: { label: string; value: React.ReactNode; sub?: React.ReactNode; tone?: "up" | "down" | "accent" }) {
  return (
    <div className="rounded-lg border border-line bg-panel px-4 py-3">
      <div className="text-[11px] font-medium uppercase tracking-wider text-muted">{keepRho(label)}</div>
      <div className={cn("mt-1 font-mono text-xl font-semibold tabular-nums text-fg", tone === "up" && "text-up", tone === "down" && "text-down", tone === "accent" && "text-accent")}>
        {value}
      </div>
      {sub ? <div className="mt-0.5 text-[11px] text-muted">{sub}</div> : null}
    </div>
  );
}

export function PageHeader({ title, children, right }: { title: string; children?: React.ReactNode; right?: React.ReactNode }) {
  return (
    <header className="mb-5 flex flex-wrap items-end justify-between gap-3">
      <div className="max-w-3xl">
        <h1 className="text-xl font-semibold tracking-tight text-fg">{title}</h1>
        {children ? <div className="mt-1.5 text-sm leading-relaxed text-muted">{children}</div> : null}
      </div>
      {right}
    </header>
  );
}

export function Missing({ what }: { what: string }) {
  return (
    <div className="rounded-lg border border-dashed border-line p-6 text-sm text-muted">
      No {what} artifact found. Run the pipeline (<code className="font-mono">make all PROFILE=small</code>) and
      <code className="ml-1 font-mono">mirage export-dashboard</code>.
    </div>
  );
}
