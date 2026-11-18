# ACO model diagnostics

These extended diagnostics use private runtime interfaces and can load a local
model or write detailed traces. The public CTest suite retains the deterministic
pager, attention, residency, routing and speculative state regressions.

From the repository root, reconfigure an existing CUDA build and build the two
diagnostics explicitly:

```sh
cmake -S . -B build-cuda -DCMAKE_PROJECT_INCLUDE="$PWD/.wiretail/execution/benchmarks/model-fixtures/project-include.cmake"
cmake --build build-cuda --parallel 16 --target test-kv-pager-model test-server-query-replay
```

This requires CMake 3.19 or later and the normal `llama`, `llama-common`, and
`server-context` targets.
Clear `CMAKE_PROJECT_INCLUDE` on the next configure to remove the local targets.
