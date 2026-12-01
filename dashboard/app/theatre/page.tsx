import type { Metadata } from "next";
import { PageHeader } from "@/components/kpi";
import { Theatre } from "@/components/theatre";
import { load } from "@/lib/data";

export const metadata: Metadata = { title: "Order Book Theatre", description: "Replay of real BTCUSDT depth versus the counterfactual market that reacts to our order." };

export default function TheatrePage() {
  const idx = load("index");
  const has = idx?.files?.includes("theatre");
  return (
    <>
      <PageHeader title="Order Book Theatre">
        Ten minutes of a held-out day, rendered twice from the same seed. Top: the historical book as recorded (L2-APPROX beyond the touch). Bottom:
        the same tape with our VWAP order inside a reactive market (ρ = 1). Differences in the book are caused by us.
      </PageHeader>
      {has ? <Theatre /> : <div className="rounded-lg border border-dashed border-line p-6 text-sm text-muted">No theatre export found.</div>}
    </>
  );
}
