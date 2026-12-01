#!/usr/bin/env bash
# Source-based C++ line coverage of core/src + core/include (clang: llvm-cov; gcc: gcovr).
# Writes artifacts/coverage_cpp.json {"line_percent": ...} and fails below MIN (default 80).
set -euo pipefail
cd "$(dirname "$0")/.."
MIN="${MIN:-80}"
cmake --preset coverage >/dev/null
cmake --build build/coverage -j "$(nproc 2>/dev/null || sysctl -n hw.ncpu)"
mkdir -p artifacts
if command -v xcrun >/dev/null && xcrun -f llvm-cov >/dev/null 2>&1; then
  COV="xcrun llvm-cov"; PROF="xcrun llvm-profdata"
else
  COV="${LLVM_COV:-llvm-cov}"; PROF="${LLVM_PROFDATA:-llvm-profdata}"
fi
if grep -q 'CMAKE_CXX_COMPILER_ID "[A-Za-z]*Clang"' build/coverage/CMakeFiles/*/CMakeCXXCompiler.cmake; then
  LLVM_PROFILE_FILE=build/coverage/tests.profraw ./build/coverage/mirage_tests >/dev/null
  $PROF merge -sparse build/coverage/tests.profraw -o build/coverage/tests.profdata
  $COV export -summary-only -instr-profile=build/coverage/tests.profdata build/coverage/mirage_tests \
    -ignore-filename-regex='(third_party|_deps|core/tests|/build/|catch2)' > build/coverage/summary.json
  $COV report -instr-profile=build/coverage/tests.profdata build/coverage/mirage_tests \
    -ignore-filename-regex='(third_party|_deps|core/tests|/build/|catch2)'
  PCT=$(python3 -c "import json;print(json.load(open('build/coverage/summary.json'))['data'][0]['totals']['lines']['percent'])")
else
  ./build/coverage/mirage_tests >/dev/null
  gcovr -r . --filter 'core/(src|include)/' --json-summary build/coverage/summary.json build/coverage
  PCT=$(python3 -c "import json;print(json.load(open('build/coverage/summary.json'))['line_percent'])")
fi
python3 -c "import json;json.dump({'line_percent': float('$PCT'), 'scope': 'core/src + core/include', 'tool': 'llvm-cov or gcovr'}, open('artifacts/coverage_cpp.json','w'), indent=2)"
echo "C++ line coverage: ${PCT}% (min ${MIN}%)"
python3 -c "import sys; sys.exit(0 if float('$PCT') >= float('$MIN') else 1)"
