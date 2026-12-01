#!/usr/bin/env bash
# Lighthouse (performance, accessibility, best practices, SEO) for every dashboard page,
# against the static export served locally. Writes artifacts/lighthouse.json; fails if any
# category on any page scores below MIN (default 90).
set -euo pipefail
cd "$(dirname "$0")/.."
MIN="${MIN:-90}"
PORT="${PORT:-4180}"
PY="${PY:-python}"
CHROME_PATH="${CHROME_PATH:-$($PY -c 'from playwright.sync_api import sync_playwright
with sync_playwright() as p: print(p.chromium.executable_path)')}"
export CHROME_PATH
tmp=$(mktemp -d)
# `serve` compresses responses like the production CDN (python's http.server does not)
npx --yes serve@14.2.4 -L -n -l "tcp://127.0.0.1:$PORT" dashboard/out >/dev/null 2>&1 &
srv=$!
trap 'kill $srv 2>/dev/null; rm -rf "$tmp"' EXIT
sleep 3
for pg in "" theatre/ fidelity/ tournament/ rl/ calibration/ performance/ data-quality/; do
  name=$(echo "${pg:-overview}" | tr -d /)
  npx --yes lighthouse@12.2.1 "http://127.0.0.1:$PORT/$pg" --quiet --chrome-flags="--headless=new --no-sandbox" \
    --only-categories=performance,accessibility,best-practices,seo --output=json --output-path="$tmp/$name.json" >/dev/null
done
$PY - "$tmp" "$MIN" <<'PY'
import json, pathlib, sys
tmp, mn = pathlib.Path(sys.argv[1]), float(sys.argv[2])
out = {}
for f in sorted(tmp.glob("*.json")):
    d = json.loads(f.read_text())
    out[f.stem] = {k: round(v["score"] * 100) for k, v in d["categories"].items()}
    print(f"{f.stem:14s}", out[f.stem])
low = {p: {k: v for k, v in s.items() if v < mn} for p, s in out.items()}
low = {p: s for p, s in low.items() if s}
json.dump({"min_required": mn, "pages": out, "below_min": low, "tool": "lighthouse 12.2.1, default mobile emulation, headless"},
          open("artifacts/lighthouse.json", "w"), indent=2)
sys.exit(1 if low else 0)
PY
