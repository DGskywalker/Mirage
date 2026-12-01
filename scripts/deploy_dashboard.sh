#!/usr/bin/env bash
# Build the static dashboard and deploy it with `vercel --prod`.
# Requires that you have run `vercel login` yourself; this script never logs in.
set -euo pipefail
cd "$(dirname "$0")/.."
[ -f .env ] && set -a && . ./.env && set +a
if ! command -v vercel >/dev/null; then echo "vercel CLI not found: npm i -g vercel" >&2; exit 1; fi
if ! vercel whoami >/dev/null 2>&1; then
  echo "Not logged in to Vercel. Run 'vercel login' yourself, then re-run this script." >&2; exit 1
fi
python -m mirage.cli export-dashboard --profile "${PROFILE:-small}"
(cd dashboard && npm ci && npm run build)
cd dashboard
url=$(vercel --prod --yes | tail -1)
echo "Deployed: $url"
echo "Set MIRAGE_DASHBOARD_URL=$url in .env and run 'make readme' to update the README link."
