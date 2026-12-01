#!/usr/bin/env bash
# 10-minute (FUZZ_SECONDS) libFuzzer run of the matching engine on Linux/clang with
# ASan+UBSan. Writes the log to artifacts/fuzz/fuzz.log and a summary json.
set -euo pipefail
cd "$(dirname "$0")/.."
SECS="${FUZZ_SECONDS:-600}"
mkdir -p artifacts/fuzz
docker build --target fuzz -t mirage-fuzz .
start=$(date -u +%Y-%m-%dT%H:%M:%SZ)
set +e
docker run --rm -e FUZZ_SECONDS="$SECS" mirage-fuzz 2>&1 | tee artifacts/fuzz/fuzz.log
rc=${PIPESTATUS[0]}
set -e
python3 - "$rc" "$SECS" "$start" <<'PY'
import json, re, sys
rc, secs, start = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
log = open("artifacts/fuzz/fuzz.log").read()
g = lambda k: (lambda m: int(m.group(1)) if m else None)(re.search(rf"stat::{k}:\s+(\d+)", log))
json.dump({"exit_code": rc, "seconds": secs, "started_utc": start, "runs": g("number_of_executed_units"),
           "execs_per_sec": g("average_exec_per_sec"), "peak_rss_mb": g("peak_rss_mb"),
           "crashed": rc != 0, "engine": "libFuzzer + ASan/UBSan (clang, Linux container)"},
          open("artifacts/fuzz/summary.json", "w"), indent=2)
PY
exit "$rc"
