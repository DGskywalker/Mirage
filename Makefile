# Mirage pipeline. `make all PROFILE=small` runs everything from a clean clone.
PROFILE ?= small
PY      ?= python
MIRAGE  ?= $(PY) -m mirage.cli
JOBS    ?= $(shell (nproc 2>/dev/null || sysctl -n hw.ncpu 2>/dev/null || echo 4))
FORCE   ?=

.PHONY: all build pyinstall cpp test test-cpp test-py sanitize fuzz data calibrate fidelity train-rl \
        tournament determinism bench figures dashboard-data readme output dashboard dashboard-serve lint clean help coverage fuzz-docker screenshots

all: build data calibrate fidelity train-rl tournament determinism bench dashboard-data figures readme output  ## full pipeline

help:
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*?## "}{printf "  %-16s %s\n", $$1, $$2}'

build: cpp pyinstall  ## C++ release build + Python extension

cpp:
	cmake --preset release
	cmake --build build/release -j $(JOBS)

pyinstall:
	$(PY) -m pip install --no-build-isolation -e ".[dev]" -q || uv pip install --no-build-isolation -e ".[dev]"

test: test-cpp test-py  ## all unit tests

test-cpp:
	ctest --test-dir build/release --output-on-failure -j $(JOBS)

test-py:
	$(PY) -m pytest -q

sanitize:  ## ASan+UBSan and TSan builds + tests
	cmake --preset asan && cmake --build build/asan -j $(JOBS) && ./build/asan/mirage_tests
	cmake --preset tsan && cmake --build build/tsan -j $(JOBS) && ./build/tsan/mirage_tests

fuzz:  ## libFuzzer run (Linux/clang; FUZZ_SECONDS=600)
	cmake --preset fuzz && cmake --build build/fuzz -j $(JOBS)
	./build/fuzz/mirage_fuzz_matching -max_total_time=$${FUZZ_SECONDS:-600}

fuzz-docker:  ## libFuzzer in a Linux container (works on macOS); writes artifacts/fuzz
	./scripts/fuzz_docker.sh

coverage:  ## Python (>=85%) and C++ (>=80%) coverage -> artifacts/coverage.json
	$(PY) -m pytest -q --cov=mirage --cov-report=json:artifacts/coverage_py.json --cov-fail-under=85
	./scripts/cpp_coverage.sh
	$(PY) -c "import json;p=json.load(open('artifacts/coverage_py.json'))['totals']['percent_covered'];c=json.load(open('artifacts/coverage_cpp.json'))['line_percent'];json.dump({'python_percent':p,'cpp_line_percent':c},open('artifacts/coverage.json','w'),indent=2)"

screenshots:  ## dashboard screenshots + Theatre GIF into output/dashboard (Playwright + ffmpeg)
	$(PY) scripts/screenshots.py

data:  ## download + normalise + integrity checks
	$(MIRAGE) data fetch --profile $(PROFILE)

calibrate:
	$(MIRAGE) calibrate --profile $(PROFILE)

fidelity:
	$(MIRAGE) fidelity --profile $(PROFILE) || [ -n "$(FORCE)" ]

train-rl:
	$(MIRAGE) train-rl --profile $(PROFILE)

tournament:
	$(MIRAGE) tournament --profile $(PROFILE) $(if $(FORCE),--force,)

determinism:
	$(MIRAGE) verify-determinism --n 10

bench:
	$(MIRAGE) bench --profile $(PROFILE)

figures:
	$(MIRAGE) figures --profile $(PROFILE)

dashboard-data:
	$(MIRAGE) export-dashboard --profile $(PROFILE)

readme:
	$(MIRAGE) readme --profile $(PROFILE)

output:  ## gather results, figures and screenshots into output/
	$(MIRAGE) collect-output

dashboard: dashboard-data  ## build the static dashboard (dashboard/out)
	cd dashboard && npm ci && npm run build

dashboard-serve:  ## serve the built dashboard locally on http://localhost:3000
	cd dashboard && npx --yes serve@14.2.4 out

lint:
	ruff check python tests
	mypy python/mirage
	clang-format --dry-run -Werror core/src/*.cpp core/include/mirage/*.hpp

clean:
	rm -rf build artifacts/cache
