import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

/** Uppercase CSS turns "ρ" into "Ρ", which reads as "P": keep the Greek letter lowercase. */
export function keepRho(node: React.ReactNode): React.ReactNode {
  const fix = (s: string, k: number) =>
    s.split("ρ").flatMap((part, i) => (i === 0 ? [part] : [<span key={`${k}-${i}`} className="normal-case">ρ</span>, part]));
  if (typeof node === "string") return node.includes("ρ") ? fix(node, 0) : node;
  if (Array.isArray(node)) return node.flatMap((n, k) => (typeof n === "string" && n.includes("ρ") ? fix(n, k) : [n]));
  return node;
}
