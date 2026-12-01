import type { Metadata, Viewport } from "next";
import Link from "next/link";
import "./globals.css";
import { Nav } from "@/components/nav";
import { load } from "@/lib/data";
import { short } from "@/lib/format";

export const metadata: Metadata = {
  title: { default: "Mirage — reactive LOB simulator", template: "%s · Mirage" },
  description:
    "Mirage: a reactive, deterministic limit-order-book simulator for execution research. Fidelity report card, execution tournament, the mirage gap, RL agent and calibration, all from real runs.",
};

export const viewport: Viewport = { themeColor: "#080b10", width: "device-width", initialScale: 1 };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  const idx = load("index");
  const ov = load("overview");
  const stamp: string | undefined = ov?.kpi?.stamp;
  return (
    <html lang="en">
      <body className="min-h-screen font-sans">
        <div className="mx-auto flex min-h-screen max-w-[1600px] flex-col lg:flex-row">
          <aside className="border-b border-line bg-panel/60 px-3 py-3 lg:sticky lg:top-0 lg:h-screen lg:w-60 lg:shrink-0 lg:border-b-0 lg:border-r lg:py-5">
            <Link href="/" className="mb-4 flex items-center gap-2 px-2" aria-label="Mirage home">
              <svg width="22" height="22" viewBox="0 0 24 24" aria-hidden="true">
                <path d="M3 18 L8 8 L12 14 L16 6 L21 18" fill="none" stroke="#22d3ee" strokeWidth="2" strokeLinejoin="round" />
                <path d="M3 20 L8 15 L12 18 L16 13 L21 20" fill="none" stroke="#22d3ee" strokeOpacity="0.35" strokeWidth="1.5" strokeLinejoin="round" />
              </svg>
              <span className="font-mono text-sm font-bold tracking-[0.2em] text-fg">MIRAGE</span>
            </Link>
            <Nav />
            <div className="mt-6 hidden space-y-1 px-2 font-mono text-[11px] text-muted lg:block">
              <div>commit {short(idx?.git_sha, 8)}</div>
              <div>profile {ov?.kpi?.profile ?? "—"}</div>
              {stamp ? <div className={stamp === "CERTIFIED" ? "text-up" : "text-warn"}>{stamp}</div> : null}
            </div>
          </aside>
          <main className="min-w-0 flex-1 px-4 py-6 lg:px-8">{children}</main>
        </div>
      </body>
    </html>
  );
}
