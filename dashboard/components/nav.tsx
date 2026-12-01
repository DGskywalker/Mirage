"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { cn } from "@/lib/utils";

const ITEMS = [
  { href: "/", label: "Overview" },
  { href: "/theatre/", label: "Order Book Theatre" },
  { href: "/fidelity/", label: "Fidelity" },
  { href: "/tournament/", label: "Tournament" },
  { href: "/rl/", label: "RL Agent" },
  { href: "/calibration/", label: "Calibration" },
  { href: "/performance/", label: "Performance & Determinism" },
  { href: "/data-quality/", label: "Data Quality" },
];

export function Nav() {
  const path = usePathname();
  const norm = (p: string) => (p.endsWith("/") ? p : p + "/");
  return (
    <nav aria-label="Main" className="flex gap-1 overflow-x-auto lg:flex-col lg:overflow-visible">
      {ITEMS.map((it) => {
        const active = norm(path ?? "/") === norm(it.href);
        return (
          <Link
            key={it.href}
            href={it.href}
            prefetch={false}
            aria-current={active ? "page" : undefined}
            className={cn(
              "whitespace-nowrap rounded-md px-3 py-2 text-[13px] transition-colors",
              active ? "bg-accent/10 text-accent ring-1 ring-accent/30" : "text-muted hover:bg-panel2 hover:text-fg",
            )}
          >
            {it.label}
          </Link>
        );
      })}
    </nav>
  );
}
