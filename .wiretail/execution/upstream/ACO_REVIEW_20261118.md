# ACO review and carry-forward

The November 18 review verified a complete cold-page recall on the production CUDA path. The model retrieved the requested page from host RAM, used it in target and draft execution and returned the expected answer. This document records that review and the integration boundaries for other models. [Recall validation](#validation-of-this-cleanup) · [Current feature and results](../../../docs/aco.md)

Reviewed against the fork's `master` at `958b444c6`. The upstream Buun tip on
November 18 was `1e50db7be`, 20 commits ahead of that base. A trial merge of
the full ACO snapshot found conflicts in `ggml/include/ggml-rpc.h` and
`src/llama-context.cpp`. The standalone MTP placement patch applied cleanly in
an index check against both bases.

## Review branches

- `plan/attention-aware-kv-paging` remains the working branch. Publication
  materials are in `../evidence/publication/`. Fork benchmark tooling and
  opt-in model diagnostics are in `../benchmarks/`. Existing server benchmarks
  and registered runtime regressions keep their normal repository locations.
- `codex/aco-review` starts at the reviewed `master` and contains a single
  public-tree snapshot. Its tree and review history contain no Wiretail
  paths. Use it to read the full change, which still spans cache ownership,
  speculative state, graph construction, CUDA kernels and server lifecycle.
- `codex/mtp-draft-kv-placement` is the independent MTP placement patch.
  `--spec-draft-kv-device gpu` uses the supported draft cache type and checks
  the realized GPU attention buffers. `--no-kv-offload` still controls the
  target. This patch uses the reviewed master’s existing memory accounting,
  MTP and KV type support. It has no ACO dependencies.

Keep ACO in the Buun fork for continued development. Start any contribution
with one independent change. Both projects' contribution guides call for human
review, disclosure of AI assistance, and coordination before a feature PR.

## Portability boundaries

| Component | Best first home | Review work |
|---|---|---|
| Independent target and draft KV placement | Buun, then base llama.cpp where it applies | Check the target and draft allocation with CPU target KV and GPU MTP. Port with a stock KV type and the memory interface available in base llama.cpp. |
| Logical page identity, residency and asynchronous publication | Potential base llama.cpp foundation | Define sequence, page-version and copy-completion invariants independent of codec. Start with a stock KV type and deterministic CPU reference cases. |
| Attention view and causal row mapping | Potential base llama.cpp foundation | Separate logical positions from physical rows. Verify partial pages, map replacement and graph reuse before exposing a public API or GGML operation. |
| Turbo4 encoded copies, score summaries, direct CUDA attention and VBR interaction | Buun | Keep byte layout, quantized kernels and codec-specific scratch planning in the backend. Keep a scalar or packed correctness oracle for kernel parity. |
| Qwen35 query capture, recurrent checkpoint/replay and server retention policy | Buun ACO initially | Treat these as providers and policy above the pager. Keep source-message boundaries and speculative rollback separate from scoring. |

## Extending attention models

Current support is the validated dense-attention Qwen35 hybrid path. The
existing code has useful boundaries in `llama-kv-pager`,
`llama-kv-residency-transaction` and `llama-kv-attention-execution`. Admission
still repeats model/backend assumptions across `llama-context`,
`llama-kv-cache` and `llama-graph`. Before adding another model, consolidate
those checks around the attention-memory owner and the actual selected backend
operation. Have the owner declare supported layer layout, position and mask
semantics, and checkpoint state. Validate the backend on the layers that run
KV attention. The startup `GPU/IGPU` check alone cannot certify a CUDA route.

For another dense model, reuse residency and publication once it can furnish
the layer mapping and prove its rewind behavior. The `qwen4exp` implementation
has separate dense and sparse paths. Flash Next uses Qwen Sparse Attention.
`llama_memory_hybrid_idx` already owns auxiliary index state. Keep the native
sparse indexer authoritative for candidate positions and map its gather to
resident physical rows after promotion. Cache/index invalidation and partial
rollback must advance together. Check dense versus sparse parity at the
position boundary, with MTP enabled and disabled. Do not enable the existing
Qwen35 probe/paged kernel by adding the architecture enum to a whitelist.

The public snapshot still includes branch changes outside the minimal pager
core, including cache accounting and VBR transaction work. These should get
independent review or be dropped from any smaller proposal after checking
dependencies. A complete ACO merge still requires a human code review, a
current-base integration and the repository CI and model coverage appropriate
to the changed APIs and backends. The quick A-B-A exercises the supported
Qwen35 route only.

## Validation of this cleanup

- CUDA compiled sources at `032b6daa3`. The API-only build disabled embedding
  the prebuilt Web UI because its archive was missing a workbox asset.
- Five focused CTests passed: argument parsing, the KV pager, router jobs,
  speculative MTP state and server prompt caching.
- The CUDA A-B-A smoke used Qwen3.8-27B, Turbo4 target and GPU draft KV,
  native MTP, 8,192 logical tokens and 4,096 hot tokens. All three requests
  returned HTTP 200. Logical page 4 retained its sequence and content identity
  while becoming host-backed and nonresident after B. A2 authenticated and
  completed a transfer, published the mapping, used that page in target and
  draft execution, and returned the expected answer. The managed server and
  ComfyUI were restored and passed health checks.
- The standalone MTP commit `af13b65df` compiled the server context and the
  affected speculative example translation units in a CPU build.
  `test-arg-parser` passed. GPU inference of the standalone patch is pending.

Raw smoke and test results are in
`/srv/ai/paged-kv/results/aco-review-20261118/`.
