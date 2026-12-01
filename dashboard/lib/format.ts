export const ALGO_LABEL: Record<string, string> = {
  twap: "TWAP",
  vwap: "VWAP",
  pov: "POV",
  almgren_chriss: "Almgren–Chriss",
  rl: "RL (PPO)",
};

export const ALGO_COLOR: Record<string, string> = {
  twap: "#60a5fa",
  vwap: "#a78bfa",
  pov: "#f59e0b",
  almgren_chriss: "#f472b6",
  rl: "#22d3ee",
};

export const algoLabel = (a: string) => ALGO_LABEL[a] ?? a;
export const algoColor = (a: string) => ALGO_COLOR[a] ?? "#94a3b8";

export function num(x: number | null | undefined, d = 2): string {
  if (x === null || x === undefined || Number.isNaN(x)) return "—";
  return x.toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
}

export function signed(x: number | null | undefined, d = 2): string {
  if (x === null || x === undefined || Number.isNaN(x)) return "—";
  return (x > 0 ? "+" : "") + num(x, d);
}

export function compact(x: number | null | undefined, d = 1): string {
  if (x === null || x === undefined || Number.isNaN(x)) return "—";
  const a = Math.abs(x);
  if (a >= 1e9) return (x / 1e9).toFixed(d) + "B";
  if (a >= 1e6) return (x / 1e6).toFixed(d) + "M";
  if (a >= 1e3) return (x / 1e3).toFixed(d) + "k";
  return x.toFixed(d);
}

export function pct(x: number | null | undefined, d = 1): string {
  if (x === null || x === undefined || Number.isNaN(x)) return "—";
  return (100 * x).toFixed(d) + "%";
}

export const short = (h: string | null | undefined, n = 10) => (h ? h.slice(0, n) : "—");
