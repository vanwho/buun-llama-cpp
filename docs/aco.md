# ACO: Attention-Aware Context Offloading

ACO is an experimental CUDA path for keeping a bounded target-model KV working
set on the GPU while retaining sealed target pages in host memory. The default
`--kv-pager off` setting uses the normal attention path. Selective attention
is an approximation: pages outside the selected set do not contribute to that
attention result.

## Architecture

```mermaid
flowchart LR
    Q[Query and page-mass evidence] --> S[Query-boundary selector]
    S --> H[GPU-resident target pages]
    H --> R[CUDA attention route]
    C[Canonical sealed pages] -->|bounded promotion| H
    H -->|clean eviction| C
    M[Native MTP KV] -. separate allocation .-> G[GPU memory]
```

Target K/V is divided into logical pages. The pager keeps a bounded hot set on
the GPU, while canonical sealed pages and their metadata live in pageable host
memory. A pinned transfer ring stages bounded copies. Clean eviction can drop
device residency after host backing and the routing summary are current. The
pager does not own recurrent state or native MTP K/V; native MTP uses a separate
full-context allocation when enabled.

Attention evidence and retrieval determine which history pages are selected at
a query boundary. The selected history is frozen for that turn. A page being
resident is not proof that a particular attention operation read it; residency,
selection, and actual kernel execution are separate facts. For an eligible
CUDA shape, execution can use contiguous dense Flash Attention, a packed
selected-page view followed by mature Turbo4 Flash Attention, or the direct
paged Turbo4 kernel. `selected_reference` is an explicit correctness
diagnostic. It is not an automatic fallback and its timing is not performance
evidence.

## Supported shape and limits

The validated Qwen3.8-27B configuration uses 256-token pages, 16 full-attention
layers, four KV heads, K/V width 256, and Turbo4 K/V (4.125 bits/value). A
complete cross-layer target page is 4,325,376 encoded bytes (4.125 MiB). The
current execution boundary is causal CUDA attention with one sequence.
Qwen3.8-Flash-Next (`qwen4exp`) and Qwen3Next are outside this boundary.

Selective routing can differ from full-context dense output and needs
model-and-prompt quality evaluation. It is not dense-equivalent. CUDA
correctness for a selected route does not establish output quality relative to
dense attention. Likewise, a page being GPU-resident does not establish that
it was attended in a measured request.

The hot-page count is a cap resolved against the target context and runtime
memory ledger. GPU memory must also fit model weights, graph and scratch space,
recurrent state, transfer staging, and any native MTP allocation. Host RAM must
fit the sealed-page backing and metadata. Pinned memory is separately bounded
by the transfer ring. `--fit off` disables automatic fitting; use it only when
you have checked the complete allocation on the target device. Unsupported
shapes, missing host backing, stale identities, unsafe eviction, or inadequate
capacity are refused rather than routed through CPU Turbo4 attention.

The available modes are `off`, `observe`, `selective`, and `exact`. `off` is
the normal dense path. `observe` collects pager evidence without selective
eviction. `selective` enables the supported selective route. `exact` requires
its exact-mode invariants and fails closed when they are not met. The optional
`--kv-router probe-rerank` selects query-boundary reranking; the default is
`legacy`.

## Automatic attention reuse

For text chat, ACO obtains source-message ranges from the rendered template,
including templates which wrap tool results in user-role delimiters. Temporary
markers are used only in a separate CPU template render: they are removed and
the result must exactly match the original prompt before any range is accepted.
The model receives the original prompt. Literal role delimiters in files and
repeated text cannot select an older question. Consecutive tool results form the
current query; a tool continuation does not restart routing from token zero.
Unsupported ambiguous chat layouts are reported explicitly instead of silently
treating the whole conversation as a new query.

The initial instruction prefix, including system/developer instructions and
tool schemas, remains in GPU attention. A small latest user goal and a contiguous
recent resident conversation receive an additional allowance of at most half of
the admitted hot pages, after reserving space for the current query and generation.
The suffix is fitted newest-first to the actual history budget; a portion of that
budget remains available for attention-ranked older pages. Already-cold recent
messages remain ranking candidates rather than causing a second transfer path.
Retention is bounded host metadata, evaluated at request boundaries; it does not
allocate another K/V pool or add a generation-token synchronization. Protected
pages participate in the existing authenticated transfer/publication path.
An instruction prefix which cannot fit together with the required write space
produces a capacity error rather than being silently evicted. The configured
hot-page count is a maximum; actual admission may be smaller.

Automatic generation-tail sizing uses one quarter of admitted H, capped at
16K tokens, inside the existing hot pool and reduced if required to retain the
instruction prefix. It is a rolling answer/reasoning window, not a full output
reservation: long answers recycle sealed older output pages. A large client
output ceiling therefore does not shrink historical attention for a short tool
reply. Explicit generation-tail settings take precedence. This changes no total
K/V or scratch allocation.
The generation allowance is a rolling current-query/output window. Query pages
which fit that window are not charged again to the historical allowance; only
query pages beyond the window reduce it. Physical target admission still checks
the complete resident set against H.

Selective ACO handles ordinary requests without an ingestion mode or file
classification. Existing prefix caching and authenticated message boundaries
remain the source of token continuity and query positions. A changed file is
new text, regardless of its name; no file registry or content hashing is added.

Clients and gateways must forward the conversation intact for native context
growth. ACO moves KV between GPU and host RAM; an external history budget that
deletes messages or substitutes retrieved summaries changes the conversation
before ACO can use it. Native prefix reuse and session serialization are
separate from such text rewriting.

When the complete request, its bounded output and speculative lookahead fit
the admitted attention capacity, ACO checks that the existing causal prefix
has valid GPU-resident rows with consistent ownership and representation.
It then consumes the full causal view through prefill, decode and native MTP,
using the existing CUDA dense/packed/direct machinery as appropriate. It skips
query routing and avoids a second pass when the completed view is certified.
An unbounded output request or incomplete/cold prefix retains selective routing.
Eligibility is rechecked after cache restoration before the query is evaluated.

For larger requests, the first query pass and replay/generation use one R+Q
rule: selected prior history R plus the bounded recent current-message/output
window Q. Selector nominations are ranking evidence, not a second provisional
attention policy. Actual successful prefill submissions establish a bounded
CPU metadata certificate of historical page identities, content versions and
causal query coverage. Commit fences those graphs before trusting the certificate.
Physical relocation, table epochs and invisible future pages do not force
replay. Normal Q-window rollover is allowed; a changed/missing historical page,
unproven coverage, content edit or representation change retains replay.

For tool continuations the query includes the native assistant response boundary,
not only the final code token in a tool payload. The retained conversation also
includes the assistant invocation which produced the result. Existing view
certificates avoid replay when the selected history is unchanged. This does not
add routing work during generation.

For supported single-sequence text Qwen35 hybrid requests using
`--kv-router probe-rerank` and larger than one configured batch, ACO can prepare
history before the real target prefill. An
internal graph runs only the leading recurrent blocks and first full-attention
layer's Q projection, using an isolated active recurrent state. Four bounded
query probes rank compatible keys in that source layer; the existing
authenticated transaction promotes complete logical page bundles across all
target attention layers. Target prefill then runs once under the frozen map.
This is an early-layer ranking approximation, explicitly distinguished from
all-layer exact-key mass. It does not duplicate model weights, full-context KV,
MTP state or prompt-length hidden activations. For the documented model its
persistent leading state is about 9.35 MiB; graph scratch is shared.

Short recall questions keep all-layer query evidence: a matched test found a
retrieval miss when using the early proxy for those questions. Unsupported
architectures/owners keep their existing path, including native sparse
indexers. These decisions are automatic and do not introduce an API ingestion
mode or depend on file names. A failure before publication discards provisional
scratch state; a failed publication fails the request rather than mixing maps.

Recurrent state and native-MTP carry remain live when reuse is proven. Required
replay still uses the existing joint checkpoint/restore path. Cached user-span
rows that lack a certificate for the new request are evaluated from the existing
user seam so a partial cached query cannot bypass its checkpoint or proof.
Exact attention retains its existing full-coverage contract, and pager-off and
observe requests retain their existing behavior.

No tensor readbacks, additional model pass, per-file lookup or generation-token
trace is used for the all-hot certificate decision. The early path adds only
its leading-block prepass, not a second full-model pass. Certificate storage is bounded by the hot-page
capacity and uses host metadata; it does not copy K/V or allocate GPU buffers.

## Extending model and backend support

- `llama_kv_pager` owns logical page identities, residency and map versions.
  `llama-kv-residency-transaction` owns transfer and publication ordering.
  `llama_kv_cache` binds that map to the actual target layer tensors. Publish a
  new map only after the relevant state has arrived, and invalidate it when the
  owning sequence or page content changes.
- `llama-kv-router-job` consumes query evidence and produces page candidates.
  Model graphs own query capture and recurrent state. Keep model-specific probe
  selection and checkpoint logic at that boundary so the pager stays independent
  of the source of the candidates.
- `llama-kv-attention-execution` describes the logical attention view. The graph
  builds its physical view, and the backend checks the layout and executes the
  kernel. The current direct CUDA route, encoded row copies, and key scoring
  use the Buun Turbo4 representation.

To add a dense model, establish its layer geometry, cache ownership and replay
semantics before enabling it in `llama_context::validate_kv_pager_capability`.
Verify the no-paging path, partial pages, graph reuse after a map change, and
checkpoint/rollback with speculation on and off. Hybrid models also need
recurrent state to advance and rewind with the selected query.

The `qwen4exp` implementation has dense and sparse attention paths. Flash Next
uses Qwen Sparse Attention, with auxiliary index state owned by
`llama_memory_hybrid_idx`. A future sparse route
should take candidates from the native indexer, preserve absolute position and
causal visibility, and resolve candidate rows through the published map. The
per-layer sparse gathers and any retained position/index state must move or
invalidate consistently with target KV. Enabling the existing Qwen35 selector
for that model would leave these contracts unimplemented.

## Build

Use the CUDA toolkit and CMake versions required by
[`docs/build.md`](build.md#cuda). Configure a Release build for the local CUDA
architecture and build the server:

```bash
cmake -B build-aco \
  -DGGML_CUDA=ON \
  -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_CUDA_ARCHITECTURES=native
cmake --build build-aco --target llama-server -j16
```

The resulting executable is `build-aco/bin/llama-server`. Use a supported
CUDA device and a Qwen3.8-27B GGUF with the documented KV geometry. The
generic build command does not imply that every CUDA card can hold a particular
model, hot set, or MTP allocation.

## Launch

The following is a validation configuration for a CUDA device with enough
memory for the complete model, runtime, a 64K-token target hot set, and
full-context native MTP. It is not a universal preset. With 256-token pages,
`--kv-hot-pages 256` caps the target hot set at 65,536 tokens. A model path and
API-key file must be supplied by the operator:

```bash
MODEL=/path/to/qwen3.8-model.gguf
API_KEY_FILE=/path/to/llama-api-keys

build-aco/bin/llama-server \
  -m "$MODEL" \
  --host 127.0.0.1 \
  --api-key-file "$API_KEY_FILE" \
  --device CUDA0 \
  -ngl 999 \
  --fit off \
  -fa on \
  -c 262144 \
  -b 1024 \
  -ub 256 \
  -np 1 \
  -ctk turbo4 \
  -ctv turbo4 \
  --spec-type draft-mtp \
  --spec-draft-n-max 2 \
  --spec-draft-kv-device gpu \
  -ctkd turbo4 \
  -ctvd turbo4 \
  --kv-pager selective \
  --kv-router probe-rerank \
  --kv-page-size 256 \
  --kv-hot-pages 256 \
  --no-context-shift \
  --ctx-checkpoints 0 \
  --cache-ram 0 \
  --no-cache-idle-slots
```

For a smaller smoke configuration, use `-c 8192 --kv-hot-pages 16`, omit the
native-MTP options, and make sure the model itself fits the selected device.
This still requires the documented model geometry; it does not establish
quality or speed for a full-context run.

For API-key setup, choose a private file containing one key per line and pass
its path through `--api-key-file`. Keep the server bound to `127.0.0.1` unless
you have separately configured network access and authentication.

## Validation

The deterministic pager, residency, routing, attention and speculative state
regressions live in `tests/`; the CUDA route is also covered by
`test-cuda-fattn-paged-turbo4`. For a model-backed smoke, load a source fact,
append unrelated content until its page becomes cold, and ask for the fact
without adding it to the new turn. Record the actual host-to-device completion,
map publication, target use and answer. These measure different parts of the
route. For speed comparisons, report the occupied context and admitted hot
pages alongside KV types, draft placement and the attention route.

This implementation and documentation were developed with AI assistance.
