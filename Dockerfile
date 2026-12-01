# syntax=docker/dockerfile:1.7
# Multi-stage image: `builder` compiles the C++ core and the Python extension; `fuzz`
# builds the libFuzzer target (clang, Linux); `runtime` is a slim image that runs the
# pipeline (`docker run mirage make all PROFILE=small`).
FROM python:3.11-slim-bookworm AS builder
RUN apt-get update && apt-get install -y --no-install-recommends \
      build-essential cmake ninja-build git clang lld libclang-rt-14-dev && rm -rf /var/lib/apt/lists/*
WORKDIR /src
COPY pyproject.toml CMakeLists.txt CMakePresets.json README.md LICENSE ./
COPY core core
COPY python python
RUN pip install --no-cache-dir scikit-build-core pybind11 \
 && pip wheel --no-build-isolation --no-deps -w /wheels .
RUN cmake --preset release && cmake --build build/release -j"$(nproc)" \
 && ./build/release/mirage_tests

FROM builder AS fuzz
RUN cmake --preset fuzz && cmake --build build/fuzz -j"$(nproc)"
ENV FUZZ_SECONDS=600
CMD ["sh", "-c", "mkdir -p /corpus && ./build/fuzz/mirage_fuzz_matching -max_total_time=${FUZZ_SECONDS} -print_final_stats=1 /corpus"]

FROM python:3.11-slim-bookworm AS runtime
RUN apt-get update && apt-get install -y --no-install-recommends make && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY --from=builder /wheels /wheels
RUN pip install --no-cache-dir /wheels/*.whl && rm -rf /wheels
COPY configs configs
COPY docs docs
COPY python/mirage/report/templates python/mirage/report/templates
COPY Makefile .env.example ./
ENV MIRAGE_DATA_DIR=/app/data MIRAGE_ARTIFACTS_DIR=/app/artifacts
# the Makefile `build` step is satisfied by the installed wheel
CMD ["sh", "-c", "make data calibrate fidelity train-rl tournament determinism bench dashboard-data figures readme PROFILE=${PROFILE:-small}"]
