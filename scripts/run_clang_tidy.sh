#!/usr/bin/env bash
# clang-tidy over the given (or all) core sources, using build/release/compile_commands.json.
set -euo pipefail
cd "$(dirname "$0")/.."
TIDY="${CLANG_TIDY:-$(command -v clang-tidy || echo /opt/homebrew/opt/llvm/bin/clang-tidy)}"
if [ ! -x "$TIDY" ]; then echo "clang-tidy not found; skipping"; exit 0; fi
[ -f build/release/compile_commands.json ] || cmake --preset release >/dev/null
files=("$@"); [ ${#files[@]} -eq 0 ] && files=(core/src/*.cpp)
"$TIDY" -p build/release --quiet "${files[@]}"
