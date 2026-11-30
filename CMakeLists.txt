cmake_minimum_required(VERSION 3.24)

# On Apple Silicon a Rosetta-translated cmake would otherwise silently build x86_64
# binaries (wrong for benchmarks and incompatible with an arm64 Python).
if(APPLE AND NOT CMAKE_OSX_ARCHITECTURES)
  execute_process(COMMAND sysctl -n hw.optional.arm64 OUTPUT_VARIABLE _MIRAGE_ARM64
                  OUTPUT_STRIP_TRAILING_WHITESPACE ERROR_QUIET)
  if(_MIRAGE_ARM64 STREQUAL "1")
    set(CMAKE_OSX_ARCHITECTURES "arm64" CACHE STRING "" FORCE)
  endif()
endif()

project(mirage VERSION 0.1.0 LANGUAGES C CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
set(CMAKE_POSITION_INDEPENDENT_CODE ON)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)

option(MIRAGE_BUILD_TESTS "Build Catch2 unit tests" ON)
option(MIRAGE_BUILD_BENCH "Build Google Benchmark suites" ON)
option(MIRAGE_BUILD_FUZZ "Build fuzz targets" ON)
option(MIRAGE_BUILD_PYTHON "Build the pybind11 module" OFF)
option(MIRAGE_LIBFUZZER "Link fuzz target against libFuzzer (-fsanitize=fuzzer)" OFF)
option(MIRAGE_COVERAGE "Instrument for source-based coverage" OFF)
set(MIRAGE_SANITIZE "" CACHE STRING "Sanitizers, e.g. address,undefined or thread")

include(FetchContent)
set(FETCHCONTENT_QUIET ON)

if(NOT CMAKE_BUILD_TYPE AND NOT CMAKE_CONFIGURATION_TYPES)
  set(CMAKE_BUILD_TYPE Release CACHE STRING "" FORCE)
endif()

set(MIRAGE_WARNINGS -Wall -Wextra -Wpedantic -Wshadow -Wconversion -Wno-sign-conversion)

if(MIRAGE_SANITIZE)
  add_compile_options(-fsanitize=${MIRAGE_SANITIZE} -fno-omit-frame-pointer -fno-sanitize-recover=all)
  add_link_options(-fsanitize=${MIRAGE_SANITIZE})
endif()
if(MIRAGE_COVERAGE)
  if(CMAKE_CXX_COMPILER_ID MATCHES "Clang")
    add_compile_options(-fprofile-instr-generate -fcoverage-mapping)
    add_link_options(-fprofile-instr-generate -fcoverage-mapping)
  else()
    add_compile_options(--coverage)
    add_link_options(--coverage)
  endif()
endif()

# ---- vendored BLAKE3 (portable C implementation only; deterministic, no SIMD dispatch)
add_library(mirage_blake3 STATIC
  core/third_party/blake3/blake3.c
  core/third_party/blake3/blake3_dispatch.c
  core/third_party/blake3/blake3_portable.c)
target_include_directories(mirage_blake3 PUBLIC core/third_party/blake3)
target_compile_definitions(mirage_blake3 PRIVATE BLAKE3_NO_SSE2 BLAKE3_NO_SSE41 BLAKE3_NO_AVX2
                                                 BLAKE3_NO_AVX512 BLAKE3_USE_NEON=0)

# ---- core library
add_library(mirage_core STATIC
  core/src/book.cpp
  core/src/matching.cpp
  core/src/replay.cpp
  core/src/agents.cpp
  core/src/simulation.cpp
  core/src/hawkes.cpp
  core/src/recorder.cpp)
target_include_directories(mirage_core PUBLIC core/include)
target_link_libraries(mirage_core PUBLIC mirage_blake3)
target_compile_options(mirage_core PRIVATE ${MIRAGE_WARNINGS})

if(MIRAGE_BUILD_TESTS)
  FetchContent_Declare(Catch2 GIT_REPOSITORY https://github.com/catchorg/Catch2.git GIT_TAG v3.7.1 GIT_SHALLOW TRUE)
  FetchContent_MakeAvailable(Catch2)
  enable_testing()
  file(GLOB MIRAGE_TEST_SOURCES CONFIGURE_DEPENDS core/tests/*.cpp)
  add_executable(mirage_tests ${MIRAGE_TEST_SOURCES})
  target_link_libraries(mirage_tests PRIVATE mirage_core Catch2::Catch2WithMain)
  find_package(Threads REQUIRED)
  target_link_libraries(mirage_tests PRIVATE Threads::Threads)
  include(Catch)
  catch_discover_tests(mirage_tests)
endif()

if(MIRAGE_BUILD_BENCH)
  set(BENCHMARK_ENABLE_TESTING OFF CACHE BOOL "" FORCE)
  set(BENCHMARK_ENABLE_GTEST_TESTS OFF CACHE BOOL "" FORCE)
  set(BENCHMARK_ENABLE_WERROR OFF CACHE BOOL "" FORCE)
  FetchContent_Declare(benchmark GIT_REPOSITORY https://github.com/google/benchmark.git GIT_TAG v1.9.1 GIT_SHALLOW TRUE)
  FetchContent_MakeAvailable(benchmark)
  add_executable(mirage_bench core/bench/bench_main.cpp)
  target_link_libraries(mirage_bench PRIVATE mirage_core benchmark::benchmark)
endif()

if(MIRAGE_BUILD_FUZZ)
  add_executable(mirage_fuzz_matching core/fuzz/fuzz_matching.cpp)
  target_link_libraries(mirage_fuzz_matching PRIVATE mirage_core)
  if(MIRAGE_LIBFUZZER)
    target_compile_options(mirage_fuzz_matching PRIVATE -fsanitize=fuzzer)
    target_link_options(mirage_fuzz_matching PRIVATE -fsanitize=fuzzer)
  else()
    # Apple clang ships no libFuzzer runtime: use the bundled standalone driver,
    # which feeds deterministic pseudo-random inputs to the same entry point.
    target_sources(mirage_fuzz_matching PRIVATE core/fuzz/standalone_driver.cpp)
  endif()
endif()

if(MIRAGE_BUILD_PYTHON)
  find_package(Python 3.11 COMPONENTS Interpreter Development.Module REQUIRED)
  if(NOT pybind11_DIR)
    execute_process(COMMAND "${Python_EXECUTABLE}" -m pybind11 --cmakedir
                    OUTPUT_VARIABLE pybind11_DIR OUTPUT_STRIP_TRAILING_WHITESPACE)
  endif()
  find_package(pybind11 CONFIG REQUIRED)
  pybind11_add_module(_core core/bindings/module.cpp)
  target_link_libraries(_core PRIVATE mirage_core)
  target_compile_definitions(_core PRIVATE MIRAGE_BUILD_TYPE="${CMAKE_BUILD_TYPE}")
  if(SKBUILD)
    install(TARGETS _core DESTINATION mirage)
  endif()
endif()
