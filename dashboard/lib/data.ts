// Server-side loader for the JSON written by `mirage export-dashboard` (build time only).
import fs from "node:fs";
import path from "node:path";

const DIR = path.join(process.cwd(), "public", "data");

export type J = any;

export function load(name: string): J | null {
  try {
    return JSON.parse(fs.readFileSync(path.join(DIR, `${name}.json`), "utf8"));
  } catch {
    return null;
  }
}
