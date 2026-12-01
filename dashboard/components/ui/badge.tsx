import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const badge = cva("inline-flex items-center gap-1 rounded px-1.5 py-0.5 font-mono text-[11px] font-semibold uppercase tracking-wide", {
  variants: {
    tone: {
      ok: "bg-up/15 text-up ring-1 ring-up/30",
      bad: "bg-down/15 text-down ring-1 ring-down/30",
      warn: "bg-warn/15 text-warn ring-1 ring-warn/30",
      info: "bg-accent/15 text-accent ring-1 ring-accent/30",
      muted: "bg-panel2 text-muted ring-1 ring-line",
    },
  },
  defaultVariants: { tone: "muted" },
});

export function Badge({ className, tone, ...p }: React.HTMLAttributes<HTMLSpanElement> & VariantProps<typeof badge>) {
  return <span className={cn(badge({ tone }), className)} {...p} />;
}

export function Synthetic() {
  return (
    <Badge tone="warn" title="Generated data, not market data">
      SYNTHETIC
    </Badge>
  );
}
